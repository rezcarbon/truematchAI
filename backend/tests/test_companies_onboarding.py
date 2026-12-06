"""Integration tests for company onboarding endpoints."""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.testclient import TestClient
from uuid import uuid4

from app.models.user import User, UserRole
from app.models.company import Company
from app.core.security import create_access_token


@pytest.mark.asyncio
class TestCompanyOnboarding:
    """Test company creation and retrieval endpoints."""

    @pytest.fixture
    async def fresh_user(self, db_session: AsyncSession):
        """Create a fresh recruiter user without a company."""
        user = User(
            email=f"recruiter_fresh_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=None,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def fresh_token(self, fresh_user):
        """Create a JWT token for the fresh user."""
        return create_access_token(subject=str(fresh_user.id), role="recruiter")

    @pytest.mark.asyncio
    async def test_create_company_unauthenticated(self, client: TestClient):
        """POST /api/v1/companies without auth returns 401."""
        response = client.post(
            "/api/v1/companies",
            json={"name": "Test Company"},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_create_company_authenticated(
        self, client: TestClient, fresh_user, fresh_token
    ):
        """Authenticated user creates company successfully (201)."""
        response = client.post(
            "/api/v1/companies",
            json={
                "name": "Acme Corp",
                "domain": "acme.com",
                "plan": "enterprise",
            },
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "Acme Corp"
        assert data["domain"] == "acme.com"
        assert data["plan"] == "enterprise"
        assert "id" in data
        assert "created_at" in data
        assert "updated_at" in data

    @pytest.mark.asyncio
    async def test_get_company_me_after_create(
        self, client: TestClient, fresh_user, fresh_token, db_session: AsyncSession
    ):
        """GET /auth/me shows company_id after creation."""
        # Create company
        create_response = client.post(
            "/api/v1/companies",
            json={"name": "My Company"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert create_response.status_code == 201
        created_company_id = create_response.json()["id"]

        # Verify GET /api/v1/companies/me returns the company
        get_response = client.get(
            "/api/v1/companies/me",
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert get_response.status_code == 200
        company_data = get_response.json()
        assert company_data["id"] == created_company_id
        assert company_data["name"] == "My Company"

    @pytest.mark.asyncio
    async def test_second_create_returns_conflict(
        self, client: TestClient, fresh_user, fresh_token
    ):
        """Second POST returns 409 conflict error."""
        # First create
        response1 = client.post(
            "/api/v1/companies",
            json={"name": "First Company"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert response1.status_code == 201

        # Second create on same user
        response2 = client.post(
            "/api/v1/companies",
            json={"name": "Second Company"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert response2.status_code == 409
        error = response2.json()
        assert "already belongs to a company" in error.get("detail", "")

    @pytest.mark.asyncio
    async def test_get_companies_me_no_company(self, db_session: AsyncSession, client: TestClient):
        """GET /api/v1/companies/me returns 404 if user has no company."""
        user = User(
            email=f"unassigned_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=None,
        )
        db_session.add(user)
        await db_session.commit()
        token = create_access_token(subject=str(user.id), role="recruiter")

        response = client.get(
            "/api/v1/companies/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_create_company_with_all_optional_fields(
        self, client: TestClient, fresh_user, fresh_token
    ):
        """Company creation accepts all optional fields from Company model."""
        response = client.post(
            "/api/v1/companies",
            json={
                "name": "Full Company",
                "domain": "full.company.com",
                "plan": "pro",
                "governance_config": {
                    "named_key_1": "value1",
                    "named_key_2": "value2",
                },
            },
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "Full Company"
        assert data["domain"] == "full.company.com"
        assert data["plan"] == "pro"
        assert data["governance_config"] == {
            "named_key_1": "value1",
            "named_key_2": "value2",
        }

    @pytest.mark.asyncio
    async def test_create_company_minimum_fields(
        self, client: TestClient, fresh_user, fresh_token
    ):
        """Company creation works with just name (required field)."""
        response = client.post(
            "/api/v1/companies",
            json={"name": "Minimal Company"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "Minimal Company"
        assert data["domain"] is None
        assert data["plan"] == "free"
        assert data["governance_config"] is None

    @pytest.mark.asyncio
    async def test_e2e_recruiter_onboarding_to_front_door(
        self, client: TestClient, fresh_user, fresh_token, db_session: AsyncSession
    ):
        """END-TO-END: Recruiter creates company, then front-door works (200)."""
        # Step 1: Create company
        company_response = client.post(
            "/api/v1/companies",
            json={"name": "Recruiter Company"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert company_response.status_code == 201

        # Step 2: Verify user now has company_id
        refresh_response = client.get(
            "/api/v1/companies/me",
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert refresh_response.status_code == 200
        assert refresh_response.json()["name"] == "Recruiter Company"

        # Step 3: POST to front-door/chat with a message should return 200 (not 400 company error)
        # Create a session for front-door
        import uuid as uuid_module
        session_id = str(uuid_module.uuid4())

        chat_response = client.post(
            f"/api/v1/front-door/chat/{session_id}",
            json={"message": "I need to hire a Senior Python Engineer"},
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        # Should return 200, not 400 due to missing company
        assert chat_response.status_code == 200


@pytest.mark.asyncio
class TestCompanyBoundaryConditions:
    """Test edge cases and boundary conditions."""

    @pytest.fixture
    async def fresh_user_bc(self, db_session: AsyncSession):
        """Create a fresh recruiter user without a company for boundary condition tests."""
        user = User(
            email=f"recruiter_bc_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=None,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def fresh_token_bc(self, fresh_user_bc):
        """Create a JWT token for the boundary condition user."""
        return create_access_token(subject=str(fresh_user_bc.id), role="recruiter")

    @pytest.mark.asyncio
    async def test_create_company_empty_name_rejected(
        self, client: TestClient, fresh_user_bc, fresh_token_bc
    ):
        """Company creation with empty name should be rejected."""
        response = client.post(
            "/api/v1/companies",
            json={"name": ""},
            headers={"Authorization": f"Bearer {fresh_token_bc}"},
        )
        # Should be 422 Unprocessable Entity due to field validation
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_create_company_long_name_accepted(
        self, client: TestClient, fresh_user_bc, fresh_token_bc
    ):
        """Company creation with max-length name should work."""
        long_name = "A" * 255
        response = client.post(
            "/api/v1/companies",
            json={"name": long_name},
            headers={"Authorization": f"Bearer {fresh_token_bc}"},
        )
        assert response.status_code == 201
        assert response.json()["name"] == long_name

    @pytest.mark.asyncio
    async def test_create_company_too_long_name_rejected(
        self, client: TestClient, fresh_user_bc, fresh_token_bc
    ):
        """Company creation with name > 255 chars should be rejected."""
        too_long_name = "A" * 256
        response = client.post(
            "/api/v1/companies",
            json={"name": too_long_name},
            headers={"Authorization": f"Bearer {fresh_token_bc}"},
        )
        assert response.status_code == 422

    @pytest.fixture
    async def user_with_company(self, db_session: AsyncSession):
        """Create a user already assigned to a company."""
        company = Company(name="Existing Company")
        db_session.add(company)
        await db_session.flush()

        user = User(
            email=f"with_company_{uuid4()}@test.com",
            password_hash="hash",
            role=UserRole.recruiter,
            company_id=company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.mark.asyncio
    async def test_user_with_existing_company_cannot_create_new(
        self, client: TestClient, user_with_company
    ):
        """User already with company cannot create a new one."""
        token = create_access_token(subject=str(user_with_company.id), role="recruiter")
        response = client.post(
            "/api/v1/companies",
            json={"name": "Another Company"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 409
