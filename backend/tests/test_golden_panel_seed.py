"""Tests for golden panel seeding endpoint."""
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.company import Company
from app.models.resume import Resume
from app.models.user import User, UserRole


@pytest.mark.asyncio
class TestGoldenPanelSeed:
    """Test POST /api/v1/companies/seed-candidates endpoint."""

    @pytest.fixture
    async def test_company(self, db_session: AsyncSession) -> Company:
        """Create a test company."""
        company = Company(
            name="Test Company",
            domain="test.example.com",
            plan="enterprise",
        )
        db_session.add(company)
        await db_session.commit()
        return company

    @pytest.fixture
    async def recruiter(self, db_session: AsyncSession, test_company: Company) -> User:
        """Create a recruiter user."""
        user = User(
            email=f"recruiter_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=test_company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def candidate_user(self, db_session: AsyncSession, test_company: Company) -> User:
        """Create a candidate user."""
        user = User(
            email=f"candidate_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.candidate,
            company_id=test_company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def recruiter_no_company(self, db_session: AsyncSession) -> User:
        """Create a recruiter without a company."""
        user = User(
            email=f"recruiter_nc_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=None,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    def golden_panel_data(self):
        """Load golden panel fixture data."""
        with open("/Users/modvader/Documents/codebase/truematchAI/backend/tests/fixtures/golden_panel.json") as f:
            return json.load(f)

    @pytest.mark.asyncio
    async def test_seed_8_candidates_success(
        self,
        client: TestClient,
        recruiter: User,
        golden_panel_data: list,
        db_session: AsyncSession,
    ):
        """Test: Recruiter seeds 8 golden panel candidates -> 201 with all created."""
        token = create_access_token(subject=str(recruiter.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": c["name"],
                    "email": c["email"],
                    "resume_text": c["resume_text"],
                    "parsed_data": c["parsed_data"],
                }
                for c in golden_panel_data
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 201, f"Expected 201, got {response.status_code}: {response.text}"
        data = response.json()

        assert len(data["created"]) == 8, f"Expected 8 created, got {len(data['created'])}"
        assert len(data["skipped"]) == 0, f"Expected 0 skipped, got {len(data['skipped'])}"

        for created in data["created"]:
            assert "candidate_id" in created
            assert "resume_id" in created
            assert "name" in created
            assert "email" in created

        for i, created in enumerate(data["created"]):
            assert created["name"] == golden_panel_data[i]["name"]
            assert created["email"] == golden_panel_data[i]["email"]

    @pytest.mark.asyncio
    async def test_seed_duplicate_idempotent(
        self,
        client: TestClient,
        recruiter: User,
        golden_panel_data: list,
        db_session: AsyncSession,
    ):
        """Test: Re-seeding same candidates -> all skipped, no duplicates."""
        token = create_access_token(subject=str(recruiter.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": c["name"],
                    "email": c["email"],
                    "resume_text": c["resume_text"],
                    "parsed_data": c["parsed_data"],
                }
                for c in golden_panel_data
            ]
        }

        response1 = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )
        assert response1.status_code == 201
        assert len(response1.json()["created"]) == 8

        response2 = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )
        assert response2.status_code == 201
        data = response2.json()
        assert len(data["created"]) == 0, f"Expected 0 created on re-seed, got {len(data['created'])}"
        assert len(data["skipped"]) == 8, f"Expected 8 skipped, got {len(data['skipped'])}"

        for skip in data["skipped"]:
            assert "email" in skip
            assert "reason" in skip

        users = await db_session.scalars(select(User).where(User.email.in_(
            [c["email"] for c in golden_panel_data]
        )))
        assert len(list(users)) == 8, "Expected no duplicate users in DB"

    @pytest.mark.asyncio
    async def test_candidate_role_forbidden(
        self,
        client: TestClient,
        candidate_user: User,
        golden_panel_data: list,
    ):
        """Test: Candidate role cannot seed -> 403."""
        token = create_access_token(subject=str(candidate_user.id), role="candidate")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": golden_panel_data[0]["name"],
                    "email": f"test_{uuid4()}@example.com",
                    "resume_text": golden_panel_data[0]["resume_text"],
                    "parsed_data": golden_panel_data[0]["parsed_data"],
                }
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_no_company_bad_request(
        self,
        client: TestClient,
        recruiter_no_company: User,
        golden_panel_data: list,
    ):
        """Test: Recruiter without company -> 400."""
        token = create_access_token(subject=str(recruiter_no_company.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": golden_panel_data[0]["name"],
                    "email": f"test_{uuid4()}@example.com",
                    "resume_text": golden_panel_data[0]["resume_text"],
                    "parsed_data": golden_panel_data[0]["parsed_data"],
                }
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 400  # ConflictError returns 409

    @pytest.mark.asyncio
    async def test_resume_text_in_supplementary(
        self,
        client: TestClient,
        recruiter: User,
        golden_panel_data: list,
        db_session: AsyncSession,
    ):
        """Test: resume_text stored in supplementary['extracted_text']."""
        token = create_access_token(subject=str(recruiter.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": golden_panel_data[0]["name"],
                    "email": golden_panel_data[0]["email"],
                    "resume_text": golden_panel_data[0]["resume_text"],
                    "parsed_data": golden_panel_data[0]["parsed_data"],
                }
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 201
        created = response.json()["created"][0]
        resume_id = created["resume_id"]

        resume = await db_session.get(Resume, resume_id)
        assert resume is not None
        assert resume.supplementary is not None
        assert "extracted_text" in resume.supplementary
        assert resume.supplementary["extracted_text"] == golden_panel_data[0]["resume_text"]
        assert resume.supplementary["source"] == "dogfood_seed"

    @pytest.mark.asyncio
    async def test_parsed_data_stored(
        self,
        client: TestClient,
        recruiter: User,
        golden_panel_data: list,
        db_session: AsyncSession,
    ):
        """Test: parsed_data stored correctly in resume."""
        token = create_access_token(subject=str(recruiter.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": golden_panel_data[0]["name"],
                    "email": golden_panel_data[0]["email"],
                    "resume_text": golden_panel_data[0]["resume_text"],
                    "parsed_data": golden_panel_data[0]["parsed_data"],
                }
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 201
        created = response.json()["created"][0]
        resume_id = created["resume_id"]

        resume = await db_session.get(Resume, resume_id)
        assert resume.parsed_data is not None
        assert "work_experience" in resume.parsed_data
        assert "skills" in resume.parsed_data
        assert "education" in resume.parsed_data

    @pytest.mark.asyncio
    async def test_all_8_emails_in_latest_pool(
        self,
        client: TestClient,
        recruiter: User,
        golden_panel_data: list,
        db_session: AsyncSession,
    ):
        """Test: All 8 seeded resumes returned by latest-100 pool query."""
        token = create_access_token(subject=str(recruiter.id), role="recruiter")
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "candidates": [
                {
                    "name": c["name"],
                    "email": c["email"],
                    "resume_text": c["resume_text"],
                    "parsed_data": c["parsed_data"],
                }
                for c in golden_panel_data
            ]
        }

        response = client.post(
            "/api/v1/companies/seed-candidates",
            json=payload,
            headers=headers,
        )

        assert response.status_code == 201

        from sqlalchemy import func, select
        resumes = await db_session.scalars(
            select(Resume)
            .order_by(Resume.created_at.desc())
            .limit(100)
        )
        resume_list = list(resumes)

        users_in_resumes = await db_session.scalars(
            select(User).where(User.id.in_([r.user_id for r in resume_list]))
        )
        emails_in_pool = {u.email for u in users_in_resumes}
        expected_emails = {c["email"] for c in golden_panel_data}

        assert expected_emails.issubset(emails_in_pool), \
            f"Not all seeded emails in pool. Missing: {expected_emails - emails_in_pool}"
