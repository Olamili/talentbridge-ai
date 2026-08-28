"""Focused unit tests for deterministic TalentBridge candidate scoring."""

import unittest

from app.core.recruitment_scorer import RecruitmentScorer
from app.models.recruitment_schemas import CandidateAction, CandidateProfile, JobProfile


class RecruitmentScorerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job = JobProfile(
            role_title="Backend Engineer",
            required_skills=["Python", "FastAPI", "SQL", "Docker"],
            preferred_skills=["AWS", "React"],
            minimum_years_experience=4,
        )

    def test_score_is_deterministic_and_explainable(self) -> None:
        candidate = CandidateProfile(
            candidate_label="Candidate 1",
            years_experience=5,
            skills=[
                {"skill": "Python", "evidence": "Built APIs"},
                {"skill": "FastAPI", "evidence": "Maintained services"},
                {"skill": "SQL", "evidence": "Used PostgreSQL"},
                {"skill": "Docker", "evidence": "Containerized apps"},
                {"skill": "AWS", "evidence": "Deployed on ECS"},
            ],
        )

        result = RecruitmentScorer.score_candidate(self.job, candidate)

        self.assertEqual(result.match_score, 90)
        self.assertEqual(result.score_breakdown.required_skills, 65)
        self.assertEqual(result.score_breakdown.preferred_skills, 10)
        self.assertEqual(result.score_breakdown.experience, 15)
        self.assertEqual(result.recommended_action, CandidateAction.INVITE_TO_INTERVIEW)
        self.assertEqual(result.missing_skills, [])
        self.assertTrue(result.bias_audit.passed)
        self.assertIn("age or date of birth", result.bias_audit.excluded_attributes)

    def test_missing_required_skills_reduce_score_and_change_action(self) -> None:
        candidate = CandidateProfile(
            candidate_label="Candidate 2",
            years_experience=2,
            skills=[{"skill": "React", "evidence": "Built interfaces"}],
        )

        result = RecruitmentScorer.score_candidate(self.job, candidate)

        self.assertEqual(result.match_score, 18)
        self.assertEqual(result.recommended_action, CandidateAction.NOT_SELECTED)
        self.assertEqual(result.missing_skills, ["Python", "FastAPI", "SQL", "Docker"])


if __name__ == "__main__":
    unittest.main()
