"""Mocked API tests that lock down the TalentBridge route contract."""

import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.models.recruitment_schemas import CandidateProfile, JobProfile
from app.services.document_parser import ParsedDocument


class RecruitmentRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        from app.main import app

        self.client = TestClient(app)

    def test_demo_screening_is_available_without_ai(self) -> None:
        response = self.client.get("/api/v1/demo-screening")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["is_demo"])
        self.assertEqual(body["candidates"][0]["match_score"], 90)

    def test_screen_candidates_returns_ranked_anonymous_results(self) -> None:
        job = JobProfile(
            role_title="Backend Engineer",
            required_skills=["Python", "FastAPI"],
            preferred_skills=["AWS"],
            minimum_years_experience=3,
        )
        first_candidate = CandidateProfile(
            candidate_label="Candidate 1",
            years_experience=4,
            skills=[
                {"skill": "Python", "evidence": "APIs"},
                {"skill": "FastAPI", "evidence": "Services"},
                {"skill": "AWS", "evidence": "Cloud deployment"},
            ],
        )
        second_candidate = CandidateProfile(
            candidate_label="Candidate 2",
            years_experience=1,
            skills=[{"skill": "Python", "evidence": "Automation"}],
        )
        parsed_document = ParsedDocument(
            filename="cv.pdf", content_type="application/pdf", extracted_text="CV text"
        )

        with (
            patch(
                "app.api.v1.recruitment_routes.extract_job_description",
                new=AsyncMock(return_value=job),
            ),
            patch(
                "app.api.v1.recruitment_routes.DocumentParser.parse",
                return_value=parsed_document,
            ),
            patch(
                "app.api.v1.recruitment_routes.extract_candidate_profile",
                new=AsyncMock(side_effect=[first_candidate, second_candidate]),
            ),
        ):
            response = self.client.post(
                "/api/v1/screen-candidates",
                data={"job_description": "Build dependable backend services using Python and FastAPI."},
                files=[
                    ("candidate_cvs", ("candidate-one.pdf", b"first", "application/pdf")),
                    ("candidate_cvs", ("candidate-two.pdf", b"second", "application/pdf")),
                ],
            )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertFalse(body["is_demo"])
        self.assertEqual(body["candidates"][0]["candidate_label"], "Candidate 1")
        self.assertEqual(body["candidates"][0]["match_score"], 100)
        self.assertEqual(body["candidates"][1]["candidate_label"], "Candidate 2")
        self.assertTrue(body["candidates"][0]["bias_audit"]["passed"])


if __name__ == "__main__":
    unittest.main()
