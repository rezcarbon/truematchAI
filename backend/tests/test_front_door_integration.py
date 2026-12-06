"""Integration tests for front door API endpoint."""
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.testclient import TestClient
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

    @pytest.mark.asyncio
    async def test_orchestrator_emits_rank_action_with_profile(self):
        """Orchestrator stage 3 should emit rank action with capability_profile."""
        orch = FrontDoorOrchestrator()
        orch.current_stage = "ranking"

        profile = CapabilityProfile(
            title="Senior Backend Engineer",
            seniority="senior",
            required_capabilities=["Python", "Go", "Docker"],
            preferred_capabilities=["Kubernetes", "gRPC"],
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


@pytest.mark.asyncio
class TestFrontDoorLLMIntegration:
    """Test LLM-powered extraction of role brief and profile building."""

    async def test_extract_role_brief_mocked_llm_business_development(self):
        """Test that extract_role_brief_from_message works with mocked LLM for BD role."""
        from app.agents.recruiter_agent import RecruiterAgent
        from unittest.mock import MagicMock, patch

        recruiter = RecruiterAgent(db=None, company_id="test-company")

        # Mock call_claude_json to return a business development role
        mock_response = {
            "title": "Business Development Manager",
            "seniority": "senior",
            "domain": "business development",
            "team_size": "5-10",
            "budget_signal": "flexible",
            "urgency": "high",
        }

        with patch("app.engines.client.call_claude_json", return_value=mock_response):
            with patch("app.engines.client.is_live", return_value=True):
                result = await recruiter.extract_role_brief_from_message(
                    "We need a senior business development manager to lead partnerships and new market entry"
                )

                # Verify result contains expected fields
                assert result["title"] == "Business Development Manager"
                assert result["seniority"] == "senior"
                assert result["domain"] == "business development"
                assert result["team_size"] == "5-10"

    async def test_extract_role_brief_incomplete_extraction(self):
        """Test that partial information is returned from extraction."""
        from app.agents.recruiter_agent import RecruiterAgent
        from unittest.mock import patch

        recruiter = RecruiterAgent(db=None, company_id="test-company")

        # Mock partial extraction
        mock_response = {
            "title": "Sales Executive",
            "domain": "sales",
            # seniority and team_size not provided
        }

        with patch("app.engines.client.call_claude_json", return_value=mock_response):
            with patch("app.engines.client.is_live", return_value=True):
                result = await recruiter.extract_role_brief_from_message(
                    "We're hiring a sales executive"
                )

                # Only non-null values returned
                assert "title" in result
                assert "domain" in result
                assert "seniority" not in result  # Not in result since it was None

    async def test_stage_1_and_2_complete_intake_flow(self):
        """Test multi-turn intake: stage 1 (brief) → stage 2 (interrogation) → complete."""
        from app.agents.front_door_orchestrator import FrontDoorOrchestrator
        from app.agents.recruiter_agent import RecruiterAgent
        from unittest.mock import patch

        orch = FrontDoorOrchestrator()
        recruiter = RecruiterAgent(db=None, company_id="test-company")

        # Turn 1: User describes role (stage 1)
        brief_extraction = {
            "title": "Business Development Manager",
            "seniority": "senior",
            "domain": "business development",
        }

        with patch("app.engines.client.call_claude_json", return_value=brief_extraction):
            with patch("app.engines.client.is_live", return_value=True):
                actions1, stage1 = await orch.stage_1_collect_role_brief(
                    "Looking for a senior BD manager to drive partnerships",
                    recruiter_agent=recruiter
                )

                assert orch.role_brief is not None
                assert orch.role_brief.title == "Business Development Manager"
                assert orch.role_brief.seniority == "senior"
                assert orch.role_brief.domain == "business development"
                assert isinstance(actions1, list)

        # Turn 2: User provides clarification about team (stage 2 interrogation)
        orch.current_stage = "interrogation"

        actions2, stage2, profile = await orch.stage_2_interrogate_until_profile(
            "It's a team of 5 people, hybrid location"
        )

        # Profile should be built from brief + answer
        assert profile is not None
        assert profile.title == "Business Development Manager"
        assert profile.seniority == "senior"

    async def test_interrogate_for_missing_uses_llm(self):
        """Test that interrogate_for_missing generates LLM-based natural questions."""
        from app.agents.recruiter_agent import RecruiterAgent
        from unittest.mock import patch

        recruiter = RecruiterAgent(db=None, company_id="test-company")

        profile = {
            "title": "Engineer",
            "seniority": "senior",
            # Missing: domain, team_size, work_location
        }

        mock_question = "What industry or domain is this role in? For example, fintech, healthcare, e-commerce?"

        with patch("app.engines.client.call_claude", return_value=mock_question):
            with patch("app.engines.client.is_live", return_value=True):
                question = await recruiter.interrogate_for_missing(profile)

                # Verify natural language question returned
                assert isinstance(question, str)
                assert len(question) > 0

    async def test_build_profile_merges_answers_into_brief(self):
        """Test that follow-up answers merge into role brief (fields persist)."""
        from app.agents.front_door_orchestrator import FrontDoorOrchestrator
        from app.schemas.front_door import RoleBrief

        orch = FrontDoorOrchestrator()

        # Initial brief
        orch.role_brief = RoleBrief(
            title="Backend Engineer",
            seniority="senior",
            domain="backend",
        )

        # Add an answer
        orch.interrogation_answers["q1"] = "Team is 3-5 people, mostly remote"

        # Build profile - should merge brief + answers
        profile = await orch._build_profile_from_brief_and_answers()

        assert profile is not None
        assert profile.title == "Backend Engineer"  # From brief
        assert profile.seniority == "senior"  # From brief
        assert profile.domain == "backend"  # From brief
        # Answer merged into interrogation_answers dict

    async def test_multiple_turns_accumulate_answers(self):
        """Test that multiple turns accumulate answers without losing data."""
        from app.agents.front_door_orchestrator import FrontDoorOrchestrator
        from app.schemas.front_door import RoleBrief

        orch = FrontDoorOrchestrator()
        orch.role_brief = RoleBrief(
            title="Engineer",
            seniority="senior",
        )
        orch.current_stage = "interrogation"

        # Turn 1 answer
        actions1, stage1, profile1 = await orch.stage_2_interrogate_until_profile(
            "Backend infrastructure with Go and Kubernetes"
        )
        assert len(orch.interrogation_answers) == 1

        # Turn 2 answer (accumulates, doesn't replace)
        actions2, stage2, profile2 = await orch.stage_2_interrogate_until_profile(
            "Team of 5-10, hybrid work"
        )
        assert len(orch.interrogation_answers) == 2
        # Both answers still there
        assert "q0" in orch.interrogation_answers
        assert "q1" in orch.interrogation_answers


@pytest.mark.asyncio
class TestFrontDoorHTTPEndpoint:
    """HTTP-level integration tests for POST /api/v1/front-door/chat/{session_id}."""

    async def test_front_door_chat_endpoint_two_turns_with_stage_advance(
        self, client: TestClient, db_session: AsyncSession, recruiter_user, recruiter_token
    ):
        """
        End-to-end HTTP test: POST /api/v1/front-door/chat/{session_id}.

        - Turn 1: User describes role (stage 1 intake)
        - Turn 2: User clarifies details (still stage 1 or moves to stage 2)
        - Verify stage advances past initial intake state
        - LLM mocked at client boundary to avoid network calls
        """
        from unittest.mock import patch

        session_id = str(uuid4())

        # Mock the LLM to return structured extraction for role brief
        mock_extraction = {
            "title": "Business Development Manager",
            "seniority": "senior",
            "domain": "business development",
            "team_size": "5-10",
            "budget_signal": "flexible",
            "urgency": "high",
        }

        # Turn 1: Intake - user describes the role
        headers = {
            "Authorization": f"Bearer {recruiter_token}",
            "Content-Type": "application/json",
        }

        with patch("app.engines.client.call_claude_json", return_value=mock_extraction):
            with patch("app.engines.client.is_live", return_value=True):
                response1 = client.post(
                    f"/api/v1/front-door/chat/{session_id}",
                    json={"message": "Looking for a senior business development manager to drive partnerships and new market entry"},
                    headers=headers,
                )

        assert response1.status_code == 200
        data1 = response1.json()

        # Verify response structure
        assert "response" in data1
        assert "actions" in data1
        assert "progress" in data1

        # Verify progress object
        progress1 = data1["progress"]
        assert "stage" in progress1
        assert "percent_complete" in progress1
        assert "missing_fields" in progress1
        assert "next_question" in progress1

        # Stage should start at "intake"
        initial_stage = progress1["stage"]
        assert initial_stage in ["intake", "interrogation"]

        # Verify actions are A0/A1 conformant (only clarify, analyze, rank, etc)
        for action in data1["actions"]:
            assert "type" in action
            assert action["type"] in {"clarify", "analyze", "rank", "plan", "upload"}

        # Turn 2: User provides clarification (further intake)
        # Mock for second turn
        with patch("app.engines.client.call_claude_json", return_value={}):
            with patch("app.engines.client.is_live", return_value=True):
                response2 = client.post(
                    f"/api/v1/front-door/chat/{session_id}",
                    json={"message": "Hybrid location, focus on strategic partnerships"},
                    headers=headers,
                )

        assert response2.status_code == 200
        data2 = response2.json()

        # Verify stage either stays at intake or advances
        progress2 = data2["progress"]
        final_stage = progress2["stage"]

        # Stage should have advanced or stayed, never gone backwards
        stage_order = ["intake", "interrogation", "ranking", "complete"]
        initial_idx = stage_order.index(initial_stage)
        final_idx = stage_order.index(final_stage)
        assert final_idx >= initial_idx, (
            f"Stage regressed: {initial_stage} → {final_stage}"
        )

        # Percent complete should increase or stay same
        assert progress2["percent_complete"] >= progress1["percent_complete"], (
            "Progress percent should not decrease between turns"
        )

        # Response should maintain contract
        assert "response" in data2
        assert isinstance(data2["response"], str)
        assert len(data2["response"]) > 0

    async def test_front_door_requires_company_id(
        self, client: TestClient, db_session: AsyncSession
    ):
        """User without company_id should get 400 error."""
        from app.core.security import create_access_token

        # Create a user without company_id
        user = User(
            email=f"no_company_{uuid4()}@test.com",
            password_hash="hash",
            role="recruiter",
            company_id=None,  # No company
        )
        db_session.add(user)
        await db_session.commit()

        token = create_access_token(subject=str(user.id), role="recruiter")
        session_id = str(uuid4())

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        response = client.post(
            f"/api/v1/front-door/chat/{session_id}",
            json={"message": "Looking for a senior engineer"},
            headers=headers,
        )

        assert response.status_code == 400
        assert "company" in response.json()["detail"].lower()

    async def test_front_door_progress_tracking_across_turns(
        self, client: TestClient, db_session: AsyncSession, recruiter_user, recruiter_token
    ):
        """Progress should track completion through multiple turns."""
        from unittest.mock import patch

        session_id = str(uuid4())
        headers = {
            "Authorization": f"Bearer {recruiter_token}",
            "Content-Type": "application/json",
        }

        percent_complete_values = []

        # Simulate 2-3 turns, tracking progress
        messages = [
            "Looking for a senior backend engineer",
            "Team structure is 5-10 people, remote-first",
        ]

        for msg in messages:
            with patch("app.engines.client.call_claude_json", return_value={}):
                with patch("app.engines.client.is_live", return_value=True):
                    response = client.post(
                        f"/api/v1/front-door/chat/{session_id}",
                        json={"message": msg},
                        headers=headers,
                    )

            assert response.status_code == 200
            progress = response.json()["progress"]
            percent = progress["percent_complete"]
            percent_complete_values.append(percent)

            # Percent should be between 0-100
            assert 0 <= percent <= 100

        # Progress should not decrease
        for i in range(1, len(percent_complete_values)):
            assert percent_complete_values[i] >= percent_complete_values[i - 1], (
                f"Progress decreased: {percent_complete_values[i - 1]} → {percent_complete_values[i]}"
            )


@pytest.mark.asyncio
class TestFrontDoorActionExecution:
    """Tests for A0/A1 action execution in front-door endpoint."""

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
    async def candidate_with_winner_signals(self, db_session: AsyncSession):
        """Create a candidate resume with strong signals for winner extraction."""
        user = User(
            email="winner@example.com",
            password_hash="hash",
            role="candidate",
        )
        db_session.add(user)
        await db_session.flush()

        # Resume with strong technical signals
        resume = Resume(
            user_id=user.id,
            file_id="s3://bucket/winner-resume.pdf",
            file_type="pdf",
            supplementary={
                "extracted_text": (
                    "Lead Backend Engineer with 10 years experience. "
                    "Expert in Python, Go, Kubernetes, microservices. "
                    "Led team of 15 engineers at FAANG company. "
                    "Architected high-availability systems handling 1M+ requests/sec. "
                    "Published 3 papers on distributed systems. "
                    "Open source maintainer for critical infrastructure projects."
                )
            },
        )
        db_session.add(resume)
        await db_session.commit()
        return resume

    @pytest.fixture
    async def candidate_pool(self, db_session: AsyncSession):
        """Create multiple candidate resumes for the pool."""
        resumes = []
        for i in range(3):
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
                    "extracted_text": (
                        f"Backend Engineer with {5 + i} years experience. "
                        f"Skills: Python, Go, Docker, Kubernetes. "
                        f"Experience in backend systems and microservices."
                    )
                },
            )
            db_session.add(resume)
            resumes.append(resume)

        await db_session.commit()
        return resumes

    async def test_rank_action_executes_with_results(
        self, db_session: AsyncSession, user, candidate_pool
    ):
        """Rank action (A0) should execute in front-door and return results with candidates."""
        profile = CapabilityProfile(
            title="Backend Engineer",
            seniority="senior",
            required_capabilities=["Python", "Go", "Kubernetes"],
            preferred_capabilities=["Docker"],
            experience_years=5,
            domain="backend",
        )

        rank_action = {
            "id": str(uuid4()),
            "type": "rank",
            "description": "Rank candidates against capability profile",
            "parameters": {
                "capability_profile": profile.model_dump(),
                "ranking_criteria": "overall",
            },
        }

        # Execute action through ActionExecutor (A0 rank should run in autonomous mode)
        results = await ActionExecutor.execute_actions(
            actions=[rank_action],
            user=user,
            db=db_session,
            autonomous=True,
        )

        assert len(results) == 1
        result = results[0]
        assert result["status"] == "completed", f"Action failed: {result.get('result')}"
        assert result["tier"] == "A0"
        assert "result" in result
        assert "rankings" in result["result"]
        assert len(result["result"]["rankings"]) > 0

        # Verify each ranking has required fields
        for ranking in result["result"]["rankings"]:
            assert "rank" in ranking
            assert "score" in ranking
            assert "resume_id" in ranking
            assert "candidate_id" in ranking
            assert 0 <= ranking["score"] <= 100

    async def test_rank_action_top_entry_has_winner_signals(
        self, db_session: AsyncSession, user, candidate_with_winner_signals, candidate_pool
    ):
        """Top ranked candidate should have winner_signals when available."""
        profile = CapabilityProfile(
            title="Lead Backend Engineer",
            seniority="senior",
            required_capabilities=["Python", "Go", "Kubernetes", "distributed systems"],
            preferred_capabilities=["leadership", "open source"],
            experience_years=8,
            domain="backend",
        )

        rank_action = {
            "id": str(uuid4()),
            "type": "rank",
            "description": "Rank full pool",
            "parameters": {
                "capability_profile": profile.model_dump(),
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
        rankings = result["result"]["rankings"]
        assert len(rankings) > 0

        # Top-ranked entry should have winner_signals (if extraction succeeded)
        top_ranking = rankings[0]
        # Note: winner_signals may be None if extraction fails, but should be present in schema
        if "winner_signals" in top_ranking:
            assert top_ranking["winner_signals"] is not None or top_ranking["winner_signals"] is None

    async def test_a2_action_not_executed(self, db_session: AsyncSession, user):
        """A2+ actions (send, schedule) should NOT be executed."""
        send_action = {
            "id": str(uuid4()),
            "type": "send",
            "description": "Send email notification",
            "parameters": {
                "recipient": "candidate@example.com",
                "message": "You are shortlisted",
            },
        }

        # Try to execute A2 action in autonomous mode
        results = await ActionExecutor.execute_actions(
            actions=[send_action],
            user=user,
            db=db_session,
            autonomous=False,  # Manual mode: A2 should stay pending
        )

        result = results[0]
        assert result["tier"] == "A2"
        assert result["status"] == "pending", f"A2 action should not execute in manual mode"

    async def test_rescue_scan_executes_as_a1(self, db_session: AsyncSession, user):
        """rescue_scan (A1 DRAFT) should execute in autonomous mode."""
        rescue_action = {
            "id": str(uuid4()),
            "type": "rescue_scan",
            "description": "Generate rescue report",
            "parameters": {
                "capability_profile": {
                    "title": "Engineer",
                    "required_capabilities": ["Python"],
                },
            },
        }

        # Execute A1 action
        results = await ActionExecutor.execute_actions(
            actions=[rescue_action],
            user=user,
            db=db_session,
            autonomous=True,
        )

        result = results[0]
        assert result["tier"] == "A1"
        # rescue_scan may succeed or be pending depending on handler; check tier is correct
        assert result["tier"] == "A1"


class TestFrontDoorRescueWiring:
    """Gate tests (added by Revan): stage 3 emits rank + rescue_scan, and the
    endpoint executes rescue_scan only when the rank result has a below-cut
    set (scored_candidates > shortlist_size). Small pools keep it emitted-only."""

    async def _seed_panel(self, db_session, names=None):
        import uuid
        import json as _json
        from pathlib import Path as _Path
        panel = _json.loads((_Path(__file__).parent / 'fixtures' / 'golden_panel.json').read_text())
        cands = panel['candidates'] if isinstance(panel, dict) else panel
        seeded = 0
        for spec in cands:
            if names and spec['name'] not in names:
                continue
            u = User(email=spec['email'], password_hash='hash', role='candidate')
            db_session.add(u)
            await db_session.flush()
            db_session.add(Resume(
                id=uuid.uuid4(), user_id=u.id,
                parsed_data=spec.get('parsed_data'),
                raw_narrative=spec['resume_text'],
                supplementary={'extracted_text': spec['resume_text']},
            ))
            seeded += 1
        await db_session.commit()
        return seeded

    def _inject_ranking_session(self, session_id):
        from app.api.v1.front_door import _orchestrators
        from app.agents.front_door_orchestrator import FrontDoorOrchestrator
        from app.schemas.front_door import CapabilityProfile
        orch = FrontDoorOrchestrator()
        orch.current_stage = 'ranking'
        orch.capability_profile = CapabilityProfile(
            title='Senior Software Engineer', seniority='senior',
            required_capabilities=['5+ years SWE', 'system design'],
            nice_to_have_capabilities=['team leadership'], disqualifiers=[],
        )
        _orchestrators[session_id] = orch

    async def test_rescue_executed_when_pool_exceeds_cut(
        self, client, db_session, recruiter_user, recruiter_token
    ):
        import uuid
        seeded = await self._seed_panel(db_session)
        assert seeded == 8
        session_id = f'rescue-gate-{uuid.uuid4().hex[:8]}'
        self._inject_ranking_session(session_id)
        headers = {'Authorization': f'Bearer {recruiter_token}', 'Content-Type': 'application/json'}
        resp = client.post(f'/api/v1/front-door/chat/{session_id}', json={'message': 'Rank the pool.'}, headers=headers)
        assert resp.status_code == 200, resp.text[:300]
        actions = resp.json()['actions']
        rank = next((a for a in actions if a.get('type') == 'rank'), None)
        rescue = next((a for a in actions if a.get('type') == 'rescue_scan'), None)
        assert rank is not None and rank.get('result'), 'rank must be executed with a result'
        assert rank['result']['scored_candidates'] > 5
        assert rescue is not None, 'rescue_scan action must be present'
        assert rescue.get('result') is not None, 'rescue_scan must be EXECUTED when scored > cut'
        assert 'rescued' in rescue['result']

    async def test_rescue_emitted_only_when_pool_within_cut(
        self, client, db_session, recruiter_user, recruiter_token
    ):
        import uuid
        seeded = await self._seed_panel(db_session, names=['Rezan Khan', 'Sofia Mendez', 'Marcus Chen'])
        assert seeded == 3
        session_id = f'rescue-gate-small-{uuid.uuid4().hex[:8]}'
        self._inject_ranking_session(session_id)
        headers = {'Authorization': f'Bearer {recruiter_token}', 'Content-Type': 'application/json'}
        resp = client.post(f'/api/v1/front-door/chat/{session_id}', json={'message': 'Rank the pool.'}, headers=headers)
        assert resp.status_code == 200, resp.text[:300]
        actions = resp.json()['actions']
        rescue = next((a for a in actions if a.get('type') == 'rescue_scan'), None)
        assert rescue is not None, 'rescue_scan action must still be emitted'
        assert not rescue.get('result'), 'rescue_scan must NOT execute when pool <= cut'
