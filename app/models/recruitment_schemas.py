"""Typed contracts for the TalentBridge candidate-screening workflow."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class CandidateAction(str, Enum):
    INVITE_TO_INTERVIEW = "invite_to_interview"
    RECRUITER_REVIEW = "recruiter_review"
    NOT_SELECTED = "not_selected"


class JobProfile(BaseModel):
    """Structured requirements extracted from a recruiter-provided job description."""

    model_config = ConfigDict(extra="forbid")

    role_title: str = Field(min_length=2, max_length=160)
    required_skills: list[str] = Field(default_factory=list, max_length=20)
    preferred_skills: list[str] = Field(default_factory=list, max_length=20)
    minimum_years_experience: float = Field(default=0, ge=0, le=50)
    company_name: str = Field(default="TalentBridge Consulting", max_length=160)
    role_summary: str = Field(default="", max_length=600)


class SkillEvidence(BaseModel):
    """A normalized skill and a short CV-grounded evidence note."""

    model_config = ConfigDict(extra="forbid")

    skill: str = Field(min_length=1, max_length=100)
    evidence: str = Field(default="", max_length=300)


class CandidateEvidence(BaseModel):
    """Extraction-only candidate facts. It deliberately contains no demographic data."""

    model_config = ConfigDict(extra="forbid")

    professional_summary: str = Field(default="", max_length=600)
    candidate_name: str = Field(default="Unknown Candidate", max_length=80)
    skills: list[SkillEvidence] = Field(default_factory=list, max_length=40)
    years_experience: float = Field(default=0, ge=0, le=60)
    certifications: list[str] = Field(default_factory=list, max_length=15)


class CandidateProfile(CandidateEvidence):
    """Candidate evidence paired with the anonymous label assigned by the API."""

    candidate_label: str = Field(min_length=1, max_length=80)


class ScoreBreakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required_skills: int = Field(ge=0, le=65)
    preferred_skills: int = Field(ge=0, le=20)
    experience: int = Field(ge=0, le=15)


class BiasAudit(BaseModel):
    """Makes the model's intentionally excluded inputs visible to reviewers."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    evaluation_factors_used: list[str]
    excluded_attributes: list[str]


class CandidateScreening(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_label: str
    match_score: int = Field(ge=0, le=100)
    recommended_action: CandidateAction
    score_breakdown: ScoreBreakdown
    key_strengths: list[str]
    missing_skills: list[str]
    matched_required_skills: list[str]
    matched_preferred_skills: list[str]
    evidence_summary: list[str]
    bias_audit: BiasAudit
    communication_draft: str


class ScreeningResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: JobProfile
    candidates: list[CandidateScreening]
    scoring_method: str
    is_demo: bool = False
