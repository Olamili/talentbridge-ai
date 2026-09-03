"""TalentBridge candidate-screening endpoints."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from app.core.recruitment_scorer import RecruitmentScorer
from app.models.recruitment_schemas import CandidateProfile, ScreeningResponse
from app.services.document_parser import DocumentParser
from app.services.recruitment_agent import extract_candidate_profile, extract_job_description

logger = logging.getLogger(__name__)

recruitment_router = APIRouter(prefix="/api/v1", tags=["Candidate Screening"])

MAX_CANDIDATES = 25
MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024


@recruitment_router.get(
    "/demo-screening",
    response_model=ScreeningResponse,
    summary="Return a deterministic TalentBridge demo screening result",
)
async def demo_screening() -> ScreeningResponse:
    return RecruitmentScorer.demo_response()


@recruitment_router.post(
    "/screen-candidates",
    response_model=ScreeningResponse,
    summary="Extract CV evidence and rank candidates against a job description",
    status_code=status.HTTP_200_OK,
)
async def screen_candidates(
    job_description: Annotated[str, Form(min_length=30, max_length=20_000)],
    candidate_cvs: Annotated[list[UploadFile], File(min_length=1, max_length=MAX_CANDIDATES)],
) -> ScreeningResponse:
    """Use Gemini for factual extraction and Python for the final, reproducible score."""
    if not candidate_cvs:
        raise HTTPException(status_code=400, detail="Upload at least one CV in PDF or DOCX format.")

    try:
        job = await extract_job_description(job_description)
    except Exception as error:
        logger.exception("Job description extraction failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The AI service could not extract job requirements. Check the model configuration and try again.",
        ) from error

    candidates: list[CandidateProfile] = []
    for index, upload in enumerate(candidate_cvs, start=1):
        filename = upload.filename or f"candidate-{index}.pdf"
        if not filename.lower().endswith((".pdf", ".docx")):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"'{filename}' is not a supported document format. Upload CVs as PDF or DOCX files.",
            )

        file_bytes = await upload.read()
        if not file_bytes:
            raise HTTPException(status_code=400, detail=f"'{filename}' is empty.")
        if len(file_bytes) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"'{filename}' exceeds the 15 MB size limit.",
            )

        try:
            parsed_document = DocumentParser.parse(file_bytes, filename, upload.content_type or "application/pdf")
            profile = await extract_candidate_profile(parsed_document, f"Candidate {index}")
            candidates.append(profile)
        except ValueError as error:
            logger.warning("Skipping '%s' due to parse error: %s", filename, error)
            error_profile = CandidateProfile(
                candidate_label=f"Candidate {index} (Error)",
                candidate_name=filename,
                professional_summary=f"Could not read PDF: {error}",
                skills=[],
                years_experience=0,
                certifications=[]
            )
            candidates.append(error_profile)
        except Exception as error:
            logger.exception("Candidate extraction failed for %s", filename)
            error_profile = CandidateProfile(
                candidate_label=f"Candidate {index} (Error)",
                candidate_name=filename,
                professional_summary=f"The AI service could not extract evidence. Error: {error}",
                skills=[],
                years_experience=0,
                certifications=[]
            )
            candidates.append(error_profile)

    return RecruitmentScorer.build_response(job, candidates)
