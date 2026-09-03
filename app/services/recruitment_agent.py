"""Gemini-backed extraction agents for TalentBridge recruitment evidence."""

from __future__ import annotations

import base64
import logging
import os
import textwrap
from typing import Any
import dotenv

dotenv.load_dotenv()

from pydantic_ai import Agent
from pydantic_ai.messages import BinaryImage

from app.models.recruitment_schemas import CandidateEvidence, CandidateProfile, JobProfile
from app.services.document_parser import ParsedDocument

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "groq:openai/gpt-oss-120b"

def validate_groq_api_key() -> None:
    if not os.getenv("GROQ_API_KEY", "").strip():
        raise RuntimeError("Missing GROQ_API_KEY in environment.")

_JOB_SYSTEM_PROMPT = textwrap.dedent(
    """
    You extract structured requirements from a job description for TalentBridge Consulting.
    Return only factual job requirements. Do not rank people, estimate candidate fit, or assign a score.

    Put essential qualifications in required_skills and nice-to-have qualifications in preferred_skills.
    Extract the company name into company_name if present, otherwise default to "TalentBridge Consulting".
    Normalize skills into concise, commonly recognized labels such as Python, FastAPI, SQL, Docker, AWS, or React.
    Only state a minimum_years_experience when the job description explicitly requires it; otherwise use 0.
    """
).strip()

_CANDIDATE_SYSTEM_PROMPT = textwrap.dedent(
    """
    You extract work-related evidence from a CV for TalentBridge Consulting.
    This is an extraction task only. Do not rank the candidate, judge suitability, recommend an action, or calculate a score.

    Extract the candidate's full name, professional skills, short evidence grounded in the CV, relevant years of experience, and certifications.
    Normalize skill labels into concise common terms such as Python, FastAPI, SQL, Docker, AWS, or React.
    Do not include email addresses, phone numbers, physical addresses, age, dates of birth, gender, race, nationality, photographs,
    schools, graduation years, or any other demographic or identifying details in the output.
    """
).strip()

_job_agent: Agent[None, JobProfile] | None = None
_candidate_agent: Agent[None, CandidateEvidence] | None = None


def _model_id() -> str:
    model = os.getenv("TALENTBRIDGE_MODEL", _DEFAULT_MODEL).strip()
    logger.info("TalentBridge extraction agent using model: %s", model)
    return model


def get_job_agent() -> Agent[None, JobProfile]:
    global _job_agent
    if _job_agent is None:
        validate_groq_api_key()
        _job_agent = Agent(
            model=_model_id(), output_type=JobProfile, system_prompt=_JOB_SYSTEM_PROMPT, retries=2
        )
    return _job_agent


def get_candidate_agent() -> Agent[None, CandidateEvidence]:
    global _candidate_agent
    if _candidate_agent is None:
        validate_groq_api_key()
        _candidate_agent = Agent(
            model=_model_id(),
            output_type=CandidateEvidence,
            system_prompt=_CANDIDATE_SYSTEM_PROMPT,
            retries=2,
        )
    return _candidate_agent


def reset_recruitment_agents() -> None:
    """Reset lazy singletons for tests and model changes."""
    global _job_agent, _candidate_agent
    _job_agent = None
    _candidate_agent = None


async def extract_job_description(job_description: str) -> JobProfile:
    try:
        result = await get_job_agent().run(
            "Extract the role requirements from this job description:\n\n" + job_description.strip()
        )
        return JobProfile.model_validate(result.output)
    except Exception as e:
        print(f"Agent Execution Error (extract_job_description): {e}")
        logger.error("Job extraction failed: %s", e)
        raise


async def extract_candidate_profile(
    parsed_document: ParsedDocument, candidate_label: str
) -> CandidateProfile:
    prompt: str | list[Any]
    if parsed_document.has_text:
        prompt = (
            "Extract professional evidence from this CV. The anonymous label is "
            f"{candidate_label}.\n\nCV text:\n{parsed_document.extracted_text}"
        )
    elif parsed_document.has_images:
        prompt_parts: list[Any] = [
            "Extract professional evidence from this scanned CV. Do not include identifying "
            f"information. The anonymous label is {candidate_label}."
        ]
        for data_uri in parsed_document.image_data_uris:
            header, encoded = data_uri.split(",", 1)
            media_type = header.split(";", 1)[0].split(":", 1)[1]
            prompt_parts.append(BinaryImage(data=base64.b64decode(encoded), media_type=media_type))
        prompt = prompt_parts
    else:
        raise ValueError("No readable text or image content was found in the uploaded CV.")

    try:
        result = await get_candidate_agent().run(prompt)
        evidence = CandidateEvidence.model_validate(result.output)
        label = evidence.candidate_name if evidence.candidate_name and evidence.candidate_name != "Unknown Candidate" else candidate_label
        return CandidateProfile(candidate_label=label, **evidence.model_dump())
    except Exception as e:
        error_msg = str(e).lower()
        if "429" in error_msg or "rate limit" in error_msg:
            logger.error("Rate limit exceeded for %s: %s", candidate_label, e)
            raise RuntimeError("API Rate Limit exceeded (429). Please try again later.") from e
        elif "json" in error_msg or "validation" in error_msg:
            logger.error("JSON decode error for %s: %s", candidate_label, e)
            raise RuntimeError("LLM failed to return valid JSON schema.") from e
        else:
            print(f"Agent Execution Error (extract_candidate_profile): {e}")
            logger.error("Candidate extraction failed: %s", e)
            raise
