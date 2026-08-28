"""Deterministic, explainable candidate scoring for TalentBridge."""

from __future__ import annotations

import re

from app.models.recruitment_schemas import (
    BiasAudit,
    CandidateAction,
    CandidateProfile,
    CandidateScreening,
    JobProfile,
    ScoreBreakdown,
    ScreeningResponse,
)


class RecruitmentScorer:
    """Scores extracted evidence only; it never receives demographic attributes."""

    REQUIRED_SKILLS_WEIGHT = 65
    PREFERRED_SKILLS_WEIGHT = 20
    EXPERIENCE_WEIGHT = 15

    _ALIASES = {
        "reactjs": "react",
        "react js": "react",
        "nodejs": "node",
        "node js": "node",
        "javascript": "js",
        "py": "python",
        "amazon web services": "aws",
        "google cloud platform": "gcp",
        "machine learning": "ml",
        "postgres": "postgresql",
    }

    _EXCLUDED_ATTRIBUTES = [
        "email address",
        "phone number",
        "home address",
        "age or date of birth",
        "gender or pronouns",
        "race, ethnicity, nationality, or religion",
        "marital or family status",
        "disability or health information",
        "photograph",
    ]

    @classmethod
    def score_candidate(
        cls, job: JobProfile, candidate: CandidateProfile
    ) -> CandidateScreening:
        required_skills = cls._unique_skills(job.required_skills)
        preferred_skills = cls._unique_skills(job.preferred_skills)
        evidence_by_skill = {
            cls._normalise_skill(item.skill): item.evidence.strip()
            for item in candidate.skills
            if cls._normalise_skill(item.skill)
        }

        matched_required = cls._matched_skills(required_skills, evidence_by_skill)
        matched_preferred = cls._matched_skills(preferred_skills, evidence_by_skill)
        missing_skills = [skill for skill in required_skills if skill not in matched_required]

        required_score = cls._weighted_score(
            len(matched_required), len(required_skills), cls.REQUIRED_SKILLS_WEIGHT
        )
        preferred_score = cls._weighted_score(
            len(matched_preferred), len(preferred_skills), cls.PREFERRED_SKILLS_WEIGHT
        )
        experience_score = cls._experience_score(
            candidate.years_experience, job.minimum_years_experience
        )
        match_score = min(100, required_score + preferred_score + experience_score)
        action = cls._recommended_action(match_score)

        strengths = cls._strengths(
            candidate, matched_required, matched_preferred, job.minimum_years_experience
        )
        evidence_summary = cls._evidence_summary(
            matched_required + matched_preferred, evidence_by_skill
        )

        return CandidateScreening(
            candidate_label=candidate.candidate_label,
            match_score=match_score,
            recommended_action=action,
            score_breakdown=ScoreBreakdown(
                required_skills=required_score,
                preferred_skills=preferred_score,
                experience=experience_score,
            ),
            key_strengths=strengths,
            missing_skills=missing_skills,
            matched_required_skills=matched_required,
            matched_preferred_skills=matched_preferred,
            evidence_summary=evidence_summary,
            bias_audit=BiasAudit(
                passed=True,
                evaluation_factors_used=[
                    "required skills evidence",
                    "preferred skills evidence",
                    "years of relevant experience",
                ],
                excluded_attributes=cls._EXCLUDED_ATTRIBUTES,
            ),
            communication_draft=cls._communication_draft(
                job.role_title, action, missing_skills, job.company_name
            ),
        )

    @classmethod
    def build_response(
        cls, job: JobProfile, candidates: list[CandidateProfile], *, is_demo: bool = False
    ) -> ScreeningResponse:
        screened = [cls.score_candidate(job, candidate) for candidate in candidates]
        screened.sort(key=lambda candidate: candidate.match_score, reverse=True)
        return ScreeningResponse(
            job=job,
            candidates=screened,
            scoring_method="65% required skills, 20% preferred skills, 15% relevant experience",
            is_demo=is_demo,
        )

    @classmethod
    def demo_response(cls) -> ScreeningResponse:
        job = JobProfile(
            role_title="Senior Backend Engineer",
            company_name="4Coretech",
            required_skills=["Python", "FastAPI", "SQL", "Docker"],
            preferred_skills=["AWS", "React"],
            minimum_years_experience=4,
            role_summary="Build reliable internal services for a growing product team.",
        )
        candidates = [
            CandidateProfile(
                candidate_label="Candidate 1",
                professional_summary="Backend engineer focused on production Python services.",
                skills=[
                    {"skill": "Python", "evidence": "Six years building backend services."},
                    {"skill": "FastAPI", "evidence": "Designed REST APIs for internal products."},
                    {"skill": "SQL", "evidence": "Maintained PostgreSQL reporting queries."},
                    {"skill": "Docker", "evidence": "Containerized deployment workflows."},
                    {"skill": "AWS", "evidence": "Deployed services on ECS and S3."},
                ],
                years_experience=6,
                certifications=["AWS Certified Developer"],
            ),
            CandidateProfile(
                candidate_label="Candidate 2",
                professional_summary="API developer with strong Python and cloud delivery experience.",
                skills=[
                    {"skill": "Python", "evidence": "Built data-intensive web services."},
                    {"skill": "FastAPI", "evidence": "Delivered partner integrations."},
                    {"skill": "SQL", "evidence": "Modeled reporting data in PostgreSQL."},
                    {"skill": "AWS", "evidence": "Supported Lambda and API Gateway workloads."},
                ],
                years_experience=4.5,
            ),
            CandidateProfile(
                candidate_label="Candidate 3",
                professional_summary="Full-stack engineer transitioning into backend ownership.",
                skills=[
                    {"skill": "Python", "evidence": "Automated internal data workflows."},
                    {"skill": "SQL", "evidence": "Created operational dashboards."},
                    {"skill": "React", "evidence": "Maintained recruiter-facing web tools."},
                ],
                years_experience=2.5,
            ),
            CandidateProfile(
                candidate_label="Candidate 4",
                professional_summary="Enterprise application developer with a Java focus.",
                skills=[
                    {"skill": "Java", "evidence": "Built Spring-based business applications."},
                    {"skill": "AWS", "evidence": "Supported cloud-hosted application workloads."},
                ],
                years_experience=7,
            ),
        ]
        return cls.build_response(job, candidates, is_demo=True)

    @classmethod
    def _normalise_skill(cls, skill: str) -> str:
        normalised = re.sub(r"[^a-z0-9+#.]+", " ", skill.lower()).strip()
        normalised = normalised.replace(".", "")
        return cls._ALIASES.get(normalised, normalised)

    @classmethod
    def _unique_skills(cls, skills: list[str]) -> list[str]:
        unique: list[str] = []
        seen: set[str] = set()
        for skill in skills:
            normalised = cls._normalise_skill(skill)
            if normalised and normalised not in seen:
                unique.append(skill.strip())
                seen.add(normalised)
        return unique

    @classmethod
    def _matched_skills(cls, job_skills: list[str], evidence_by_skill: dict[str, str]) -> list[str]:
        return [
            skill for skill in job_skills if cls._normalise_skill(skill) in evidence_by_skill
        ]

    @classmethod
    def _weighted_score(cls, matched: int, total: int, weight: int) -> int:
        return weight if total == 0 else round(weight * matched / total)

    @classmethod
    def _experience_score(cls, years: float, minimum_years: float) -> int:
        if minimum_years == 0:
            return cls.EXPERIENCE_WEIGHT
        return round(cls.EXPERIENCE_WEIGHT * min(years / minimum_years, 1))

    @staticmethod
    def _recommended_action(score: int) -> CandidateAction:
        if score >= 75:
            return CandidateAction.INVITE_TO_INTERVIEW
        if score >= 50:
            return CandidateAction.RECRUITER_REVIEW
        return CandidateAction.NOT_SELECTED

    @staticmethod
    def _strengths(
        candidate: CandidateProfile,
        matched_required: list[str],
        matched_preferred: list[str],
        minimum_years: float,
    ) -> list[str]:
        strengths = list(matched_required[:3]) + list(matched_preferred[:2])
        if candidate.years_experience >= minimum_years and minimum_years > 0:
            strengths.append(f"{candidate.years_experience:g} years of relevant experience")
        return strengths or ["Relevant evidence was limited in the submitted CV"]

    @staticmethod
    def _evidence_summary(skills: list[str], evidence_by_skill: dict[str, str]) -> list[str]:
        summary: list[str] = []
        for skill in skills[:4]:
            evidence = evidence_by_skill.get(RecruitmentScorer._normalise_skill(skill))
            if evidence:
                summary.append(f"{skill}: {evidence}")
        return summary

    @staticmethod
    def _communication_draft(
        role_title: str, action: CandidateAction, missing_skills: list[str], company_name: str
    ) -> str:
        if action == CandidateAction.INVITE_TO_INTERVIEW:
            return (
                f"Hello,\n\nThank you for your interest in the {role_title} opportunity. "
                "We would like to invite you to a first interview to discuss your experience. "
                f"Please share your availability for the coming week.\n\nRegards,\n{company_name}"
            )
        if action == CandidateAction.RECRUITER_REVIEW:
            return (
                f"Hello,\n\nThank you for your interest in the {role_title} opportunity. "
                "Our recruiting team is reviewing your experience alongside the role requirements and "
                f"will be in touch with next steps.\n\nRegards,\n{company_name}"
            )
        gap_note = ", ".join(missing_skills[:3]) or "the role's core requirements"
        return (
            f"Hello,\n\nThank you for taking the time to apply for the {role_title} opportunity. "
            f"For this role, we are moving forward with candidates whose recent experience more closely "
            f"aligns with {gap_note}. We appreciate your interest and wish you every success.\n\n"
            f"Regards,\n{company_name}"
        )
