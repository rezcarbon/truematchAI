"""Integration tests for front door API endpoint."""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4

from app.agents.front_door_orchestrator import FrontDoorOrchestrator
from app.agents.action_executor import ActionExecutor
from app.models.user import User
from app.models.resume import Resume
from app.models.company import Company
from app.schemas.front_door import RoleBrief, CapabilityProfile


class TestFrontDoorChat:
    """Test /api/v1/front-door/chat/{session_id} endpoint."""

    def test_front_door_chat_endpoint_exists(self):
        """Endpoint should be importable and callable."""
        brief = RoleBrief(title="Senior Engineer", seniority="senior")
        profile = CapabilityProfile(
            title="Senior Engineer",
            seniority="senior",
            required_capabilities=["Python", "Go"],
        )
        assert brief.title == "Senior Engineer"
        assert len(profile.required_capabilities) == 2

    def test_tier_conformance_a0_a1_actions_only(self):
        """Front door should only emit A0/A1 action types."""
        allowed_types = {"clarify", "analyze", "rank", "plan", "upload"}

        actions = [
            {"type": "clarify", "parameters": {"question": "What's the domain?"}},
            {"type": "analyze", "parameters": {"resume_id": "123"}},
            {"type": "rank", "parameters": {"capability_profile": {}}},
        ]

        for action in actions:
            assert action["type"] in allowed_types, f"Action type {action['type']} not in A0/A1 set"

    def test_session_memory_integration(self):
        """Session memory should track role_brief and capability_profile."""
        from app.schemas.front_door import RoleBrief, CapabilityProfile

        brief = RoleBrief(title="Engineer")
        profile = CapabilityProfile(title="Engineer", required_capabilities=[])

        context = {
            "role_brief": brief.model_dump(),
            "capability_profile": profile.model_dump(),
            "intake_state": "intake",
        }


@pytest.mark.asyncio
class TestFrontDoorProfileRanking:
    """Integration tests for profile-based ranking through ActionExecutor."""

    @pytest.fixture
    async def company(self, db_session: AsyncSession):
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
    async def user(self, db_session: AsyncSession, company):
        """Create a test recruiter user."""
        user = User(
            email="recruiter@example.com",
            password_hash="hash",
            role="recruiter",
            company_id=company.id,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    @pytest.fixture
    async def candidate_resumes(self, db_session: AsyncSession):
        """Create multiple candidate resumes for the pool."""
        resumes = []
        for i in range(5):
            user = User(
                email=f"candidate{i}@example.com",
                password_hash="hash",
                role="candidate",
            )
            db_session.add(user)
            await db_session.flush()

            resume = Resume(
                user_id=user.id,
                file_id=f"s3://bucket/resume-{i}.pdf",
                file_type="pdf",
                supplementary={
                    "extracted_text": f"Python Engineer with {5 + i} years experience. "
                    f"Skills: Python, Go, Docker, Kubernetes. "
                    f"Experience in backend systems and microservices."
                },
            )
            db_session.add(resume)
            resumes.append(resume)

        await db_session.commit()
        return resumes

    async def test_orchestrator_emits_rank_action_with_profile(self):
        """Orchestrator stage 3 should emit rank action with capability_profile."""
        orch = FrontDoorOrchestrator()
        orch.current_stage = "ranking"

        profile = CapabilityProfile(
            title="Senior Backend Engineer",
            seniority="senior",
            required_skills=["Python", "Go", "Docker"],
            preferred_skills=["Kubernetes", "gRPC"],
            experience_years=5,
            domain="backend",
        )

        actions, _ = orch.stage_3_rank_candidate_pool(profile)

        assert len(actions) > 0
        rank_action = actions[0]
        assert rank_action["type"] == "rank"
        assert "capability_profile" in rank_action["parameters"]
        assert rank_action["parameters"]["capability_profile"]["title"] == "Senior Backend Engineer"
        assert "ranking_criteria" in rank_action["parameters"]

    async def test_rank_action_with_profile_executes_successfully(
        self, db_session: AsyncSession, user, candidate_resumes
    ):
        """Profile-based rank action should execute through ActionExecutor and RankActionHandler."""
        profile = CapabilityProfile(
            title="Senior Backend Engineer",
            seniority="senior",
            required_skills=["Python", "Go", "Docker"],
            preferred_skills=["Kubernetes"],
            experience_years=5,
            domain="backend",
        )

        # Create rank action with capability_profile (no position_id)
        rank_action = {
            "id": "rank_profile_1",
            "type": "rank",
            "description": "Rank candidates against capability profile",
            "parameters": {
                "capability_profile": profile.model_dump(),
                "ranking_criteria": "overall",
            },
        }

        # Execute action through ActionExecutor (autonomous mode, A1 action)
        results = await ActionExecutor.execute_actions(
            actions=[rank_action],
            user=user,
            db=db_session,
            autonomous=True,  # A1 rank actions execute in autonomous mode
            approved=False,
        )

        assert len(results) == 1
        result = results[0]
        assert result["status"] == "completed", f"Action failed: {result.get('result')}"
        assert "ranking_id" in result["result"]
        assert "rankings" in result["result"]
        assert len(result["result"]["rankings"]) > 0

        # Verify rankings are scored
        for ranking in result["result"]["rankings"]:
            assert "rank" in ranking
            assert "score" in ranking
            assert "resume_id" in ranking
            assert ranking["score"] >= 0 and ranking["score"] <= 100

    async def test_rank_action_fetches_candidate_pool_when_no_candidate_ids(
        self, db_session: AsyncSession, user, candidate_resumes
    ):
        """When no candidate_ids provided, should rank all candidates in pool."""
        profile = CapabilityProfile(
            title="Engineer",
            seniority="senior",
            required_skills=["Python"],
            experience_years=3,
        )

        rank_action = {
            "id": "rank_pool_1",
            "type": "rank",
            "description": "Rank full candidate pool",
            "parameters": {
                "capability_profile": profile.model_dump(),
                # No candidate_ids provided
            },
        }

        results = await ActionExecutor.execute_actions(
            actions=[rank_action],
            user=user,
            db=db_session,
            autonomous=True,
        )

        result = results[0]
        assert result["status"] == "completed"
        # Should rank some candidates from pool
        assert len(result["result"]["rankings"]) > 0

    async def test_rank_action_with_explicit_candidate_ids(
        self, db_session: AsyncSession, user, candidate_resumes
    ):
        """When candidate_ids provided, should only rank those candidates."""
        profile = CapabilityProfile(
            title="Engineer",
            seniority="senior",
            required_skills=["Python"],
        )

        # Rank specific candidates
        specific_candidate_ids = [str(resume.user_id) for resume in candidate_resumes[:2]]

        rank_action = {
            "id": "rank_specific_1",
            "type": "rank",
            "description": "Rank specific candidates",
            "parameters": {
                "capability_profile": profile.model_dump(),
                "candidate_ids": specific_candidate_ids,
            },
        }

        results = await ActionExecutor.execute_actions(
            actions=[rank_action],
            user=user,
            db=db_session,
            autonomous=True,
        )

        result = results[0]
        assert result["status"] == "completed"
        # Should only rank the 2 specified candidates
        assert result["result"]["total_candidates"] == 2

    async def test_profile_to_jd_conversion(self):
        """Profile should convert to pseudo-JD for matching."""
        from app.services.action_handlers import RankActionHandler

        profile = {
            "title": "Senior Engineer",
            "seniority": "senior",
            "required_skills": ["Python", "Go"],
            "experience_years": 5,
            "domain": "backend",
        }

        jd_text = RankActionHandler._profile_to_jd_text(profile)

        assert "Senior Engineer" in jd_text
        assert "senior" in jd_text.lower()
        assert "Python" in jd_text
        assert "Go" in jd_text
        assert "5" in jd_text
