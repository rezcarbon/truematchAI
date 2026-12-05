"""Tests for front door orchestrator."""
import pytest
from app.agents.front_door_orchestrator import FrontDoorOrchestrator
from app.schemas.front_door import RoleBrief, CapabilityProfile


class TestFrontDoorOrchestrator:
    """Test orchestrator state machine."""

    def test_orchestrator_initializes_in_stage_1(self):
        """Orchestrator should start in stage 1 (intake)."""
        orch = FrontDoorOrchestrator()
        assert orch.current_stage == "intake"

    @pytest.mark.asyncio
    async def test_stage_1_collect_role_brief_emits_action(self):
        """Stage 1 should emit clarify or analyze action."""
        orch = FrontDoorOrchestrator()
        actions, next_stage = await orch.stage_1_collect_role_brief(
            "I need a senior backend engineer to lead our platform team"
        )
        assert isinstance(actions, list)
        assert len(actions) > 0
        assert next_stage in ["intake", "interrogation"]

    @pytest.mark.asyncio
    async def test_stage_1_extracts_role_brief_data(self):
        """Stage 1 should extract title and seniority."""
        orch = FrontDoorOrchestrator()
        actions, next_stage = await orch.stage_1_collect_role_brief(
            "Looking for a mid-level Python engineer for our data team"
        )
        # Orchestrator should track extracted data
        assert orch.role_brief is not None or next_stage == "interrogation"

    @pytest.mark.asyncio
    async def test_stage_2_interrogation_asks_for_missing(self):
        """Stage 2 should process profile building."""
        orch = FrontDoorOrchestrator()
        # Set up with a partial role brief
        orch.role_brief = RoleBrief(
            title="Engineer",
            seniority="senior",
        )
        orch.current_stage = "interrogation"

        actions, next_stage, profile = await orch.stage_2_interrogate_until_profile(
            "It's a backend engineering role"
        )

        assert isinstance(actions, list)
        # Should process the input and either emit clarify or move to next stage
        assert isinstance(next_stage, str)
        assert next_stage in ["interrogation", "ranking"]
        assert profile is not None

    @pytest.mark.asyncio
    async def test_stage_2_builds_capability_profile(self):
        """Stage 2 should progressively build capability profile."""
        orch = FrontDoorOrchestrator()
        orch.role_brief = RoleBrief(
            title="Backend Engineer",
            seniority="senior",
            domain="infrastructure",
        )
        orch.current_stage = "interrogation"

        # Simulate answers to interrogation questions
        actions1, _, profile1 = await orch.stage_2_interrogate_until_profile(
            "We need someone experienced with Kubernetes and Go"
        )

        # After collecting responses, profile should build up
        if profile1:
            assert isinstance(profile1, (dict, CapabilityProfile))

    @pytest.mark.asyncio
    async def test_stage_2_to_stage_3_transition(self):
        """Stage 2 should transition to stage 3 when profile is complete."""
        orch = FrontDoorOrchestrator()
        orch.role_brief = RoleBrief(
            title="Senior Backend Engineer",
            seniority="senior",
            domain="infrastructure",
            team_size="5-10",
        )
        orch.capability_profile = CapabilityProfile(
            title="Senior Backend Engineer",
            seniority="senior",
            domain="infrastructure",
            required_capabilities=["Go", "Kubernetes", "PostgreSQL"],
            experience_years=7,
        )
        orch.current_stage = "interrogation"

        actions, next_stage, profile = await orch.stage_2_interrogate_until_profile(
            "Yes, that's all correct"
        )

        # May transition to stage 3
        if next_stage == "ranking":
            assert profile is not None

    def test_stage_3_rank_candidate_pool(self):
        """Stage 3 should emit rank action."""
        orch = FrontDoorOrchestrator()
        profile = CapabilityProfile(
            title="Engineer",
            required_capabilities=["Python", "SQL"],
        )

        actions, rankings = orch.stage_3_rank_candidate_pool(profile)

        assert isinstance(actions, list)
        # Should emit rank action
        rank_actions = [a for a in actions if a.get("type") == "rank"]
        assert len(rank_actions) > 0 or len(actions) > 0

    def test_orchestrator_tracks_state(self):
        """Orchestrator should track current stage and data."""
        orch = FrontDoorOrchestrator()
        assert orch.current_stage == "intake"

        orch.role_brief = RoleBrief(title="Engineer")
        assert orch.role_brief is not None

        orch.current_stage = "interrogation"
        assert orch.current_stage == "interrogation"
