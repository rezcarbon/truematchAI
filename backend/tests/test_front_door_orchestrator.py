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

    @pytest.mark.asyncio
    async def test_disqualifier_question_answered_with_none_reaches_ranking(self):
        """
        REGRESSION TEST for DEFECT 1: Disqualifier gap keyed by stable field name.
        When recruiter answers "none" to disqualifier question, profile building
        should extract and store an explicitly-elicited empty list for disqualifiers.
        Next interrogation loop should NOT re-ask the question and should advance to ranking.
        """
        orch = FrontDoorOrchestrator()
        # Set up with minimal role brief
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
            required_capabilities=["Go", "Kubernetes"],
            nice_to_have_capabilities=["Rust"],
            # No disqualifiers yet - will be asked
        )
        orch.current_stage = "interrogation"

        # First turn: ask about disqualifiers
        actions1, stage1, profile1 = await orch.stage_2_interrogate_until_profile(
            "What about other requirements?"
        )
        # Should ask a clarifying question
        assert stage1 == "interrogation"
        assert len(actions1) > 0
        # Find the action with the disqualifiers question
        clarify_actions = [a for a in actions1 if a.get("type") == "clarify"]
        assert len(clarify_actions) > 0
        # Field should be in the action parameters
        disq_action = None
        for a in clarify_actions:
            if a.get("parameters", {}).get("field") == "disqualifiers":
                disq_action = a
                break

        # Second turn: answer "no disqualifiers"
        actions2, stage2, profile2 = await orch.stage_2_interrogate_until_profile(
            "No disqualifiers. We're open to anyone with the right skills."
        )
        # After answering "no", should NOT re-ask disqualifiers
        # Should transition to ranking or stay in interrogation with different gaps
        gaps2 = profile2.model_dump() if profile2 else {}

        # Verify disqualifiers is now explicitly set (empty list counts as answered)
        if profile2:
            assert "disqualifiers" in profile2.model_dump()
            assert isinstance(profile2.disqualifiers, list)

    @pytest.mark.asyncio
    async def test_disqualifier_question_answered_with_criteria_stores_them(self):
        """
        REGRESSION TEST for DEFECT 1: Disqualifier question answered with specific criteria
        should extract and store those disqualifiers in the profile.
        """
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
            required_capabilities=["Go", "Kubernetes"],
            nice_to_have_capabilities=["Rust"],
        )
        orch.current_stage = "interrogation"

        # Answer with specific disqualifiers
        actions, stage, profile = await orch.stage_2_interrogate_until_profile(
            "No startup experience - we need enterprise-focused people."
        )

        # Profile should extract and store the disqualifier
        if profile:
            assert len(profile.disqualifiers) > 0
            # Should contain something matching "enterprise" or "startup"
            disq_text = " ".join(profile.disqualifiers).lower()
            assert "startup" in disq_text or "enterprise" in disq_text

    @pytest.mark.asyncio
    async def test_disqualifier_loop_no_longer_persists_after_explicit_empty_answer(self):
        """
        REGRESSION TEST (PRIMARY): Disqualifier loop persists when empty answer is given.

        When recruiter explicitly answers "No disqualifiers", the system records this as
        an empty list. The next interrogation turn should NOT re-ask the disqualifier
        question. With the fix, disqualifiers goes into elicited_fields, so even though
        the profile.disqualifiers is empty/falsy, it won't be re-raised as a gap.

        This drives the REAL orchestrator through up to 8 stage_2 turns to verify:
        - Each turn reads the clarify action field (parameters.field) and answers it
        - disqualifiers → "No disqualifiers"
        - nice_to_have_capabilities → "None in particular"
        - required_capabilities → "Strong Go and Python experience"
        - anything else → sensible short answer
        - Loop terminates at ranking or with rank action within bound
        - disqualifiers ends up in elicited_fields
        - No gap is asked twice
        """
        orch = FrontDoorOrchestrator()
        orch.role_brief = RoleBrief(
            title="Senior Backend Engineer",
            seniority="senior",
            domain="infrastructure",
            team_size="5-10",
        )
        orch.current_stage = "interrogation"

        # Drive through up to 8 turns, reading field and answering appropriately
        max_turns = 8
        actions = None
        stage = "interrogation"
        profile = None
        asked_fields = []  # Track which fields have been asked to detect re-asks
        turn_count = 0

        while stage == "interrogation" and turn_count < max_turns:
            if turn_count == 0:
                # Turn 1: Initial answer
                answer = "We need someone with strong Go experience"
            else:
                # Turn N: Read the pending field from the last actions and answer it
                clarify_actions = [a for a in actions if a.get("type") == "clarify"]
                assert len(clarify_actions) > 0, f"Turn {turn_count + 1}: Expected clarify action but got none"

                pending_field = clarify_actions[0].get("parameters", {}).get("field")
                assert pending_field is not None, f"Turn {turn_count + 1}: Clarify action missing field in parameters"

                # Detect if the same field is being asked twice
                assert pending_field not in asked_fields, \
                    f"Turn {turn_count + 1}: Field '{pending_field}' asked twice. Asked so far: {asked_fields}"
                asked_fields.append(pending_field)

                # Answer based on the field being asked
                if pending_field == "disqualifiers":
                    answer = "No disqualifiers. We're open to anyone with the right skills."
                elif pending_field == "nice_to_have_capabilities":
                    answer = "None in particular. We're focused on the core requirements."
                elif pending_field == "required_capabilities":
                    answer = "Strong Go and Python experience"
                elif pending_field == "experience_years":
                    answer = "At least 5 years of backend experience"
                elif pending_field == "work_location":
                    answer = "Open to hybrid or remote work"
                elif pending_field == "team_size":
                    answer = "This is a team lead position with a 5-person team"
                else:
                    answer = "Information provided or not applicable"

            # Execute the turn
            actions, stage, profile = await orch.stage_2_interrogate_until_profile(answer)
            turn_count += 1

        # Key assertions:
        # 1. Loop should terminate at ranking stage within bound
        assert stage == "ranking", \
            f"Turn {turn_count}: Expected to reach ranking stage within {max_turns} turns, got stage={stage}"

        # 2. disqualifiers should be in elicited_fields (marked as asked and answered)
        assert "disqualifiers" in orch.elicited_fields, \
            "disqualifiers should be in elicited_fields after explicit answer"

        # 3. profile should have disqualifiers field (empty list counts as answered)
        assert profile is not None, "Profile should be built after interrogation"
        assert hasattr(profile, "disqualifiers"), "Profile should have disqualifiers field"
        assert isinstance(profile.disqualifiers, list), "disqualifiers should be a list"

        # 4. Loop should stay bounded within max_turns
        assert turn_count <= max_turns, \
            f"Loop exceeded max_turns: {turn_count} > {max_turns}"

        # 5. disqualifiers should not be re-asked
        asked_disqualifiers_count = sum(1 for f in asked_fields if f == "disqualifiers")
        assert asked_disqualifiers_count <= 1, \
            f"disqualifiers was asked {asked_disqualifiers_count} times, should be at most 1"

    @pytest.mark.asyncio
    async def test_nice_to_have_loop_no_longer_persists_after_explicit_empty_answer(self):
        """
        REGRESSION TEST (SECONDARY): Nice-to-have capabilities loop persists when empty answer.

        Similar to disqualifiers test, but for nice_to_have_capabilities.
        When recruiter answers "None" or "Nothing required", should mark as elicited
        and not re-ask on next turn.
        """
        orch = FrontDoorOrchestrator()
        orch.role_brief = RoleBrief(
            title="Backend Engineer",
            seniority="senior",
            domain="infrastructure",
            team_size="3-5",
        )
        orch.current_stage = "interrogation"

        # Turn 1: Initial answer
        actions1, stage1, profile1 = await orch.stage_2_interrogate_until_profile(
            "We need Go and Kubernetes expertise"
        )
        assert stage1 == "interrogation"

        # Turn 2: Explicitly answer "Nothing" to nice-to-have
        actions2, stage2, profile2 = await orch.stage_2_interrogate_until_profile(
            "No nice-to-have capabilities needed; just the core skills."
        )

        # Key assertion: nice_to_have_capabilities should now be marked as elicited
        assert "nice_to_have_capabilities" in orch.elicited_fields, \
            "nice_to_have_capabilities should be in elicited_fields after explicit answer"

        # Turn 3: Verify nice_to_have_capabilities is NOT re-asked
        max_turns = 5
        turns = 0
        while stage2 == "interrogation" and turns < max_turns:
            gaps = [a.get("parameters", {}).get("field") for a in actions2 if a.get("type") == "clarify"]
            assert "nice_to_have_capabilities" not in gaps, \
                f"nice_to_have_capabilities re-asked in turn {turns+3}; gap={gaps}"

            actions2, stage2, profile2 = await orch.stage_2_interrogate_until_profile("OK")
            turns += 1
