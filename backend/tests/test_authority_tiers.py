"""Phase 0 eval harness v1 — authority tier enforcement.

The agent eval story has two layers: (1) this suite, which proves the
tier policy mechanically — classification is total, A3 is refused in
every mode, A2 needs approval evidence, unknown types fail closed;
(2) product-level golden-role evals (approval-without-edit rate), which
need live tenant data and land with the Phase 2 pilots.
"""
import pytest

from app.agents.authority import ActionTier, classify_action_type, may_execute


class TestClassification:
    @pytest.mark.parametrize("action_type,expected", [
        ("rank", ActionTier.OBSERVE),
        ("analyze", ActionTier.OBSERVE),
        ("clarify", ActionTier.OBSERVE),
        ("plan", ActionTier.DRAFT),
        ("upload", ActionTier.DRAFT),
        ("schedule", ActionTier.ACT),
        ("approve", ActionTier.ACT),
        ("send", ActionTier.ACT),
    ])
    def test_registered_types(self, action_type, expected):
        assert classify_action_type(action_type) is expected

    def test_case_insensitive(self):
        assert classify_action_type("SEND") is ActionTier.ACT
        assert classify_action_type(" Rank ") is ActionTier.OBSERVE

    @pytest.mark.parametrize("action_type", [
        "reject", "reject_candidate", "final_decision", "final_judgement",
        "negotiate", "negotiate_terms", "share_candidate", "disclose",
    ])
    def test_never_types(self, action_type):
        assert classify_action_type(action_type) is ActionTier.NEVER

    def test_unknown_type_fails_closed(self):
        assert classify_action_type("teleport_candidate") is ActionTier.ACT
        assert classify_action_type("") is ActionTier.ACT


class TestMayExecute:
    def test_never_never(self):
        assert not may_execute(ActionTier.NEVER, autonomous=True,
                               context_approved=True, action_approved=True)

    def test_act_requires_approval_evidence(self):
        assert not may_execute(ActionTier.ACT, autonomous=True)
        assert may_execute(ActionTier.ACT, autonomous=True, context_approved=True)
        assert may_execute(ActionTier.ACT, autonomous=True, action_approved=True)

    def test_act_never_executes_in_manual_mode(self):
        assert not may_execute(ActionTier.ACT, autonomous=False,
                               context_approved=True, action_approved=True)

    def test_observe_and_draft(self):
        assert may_execute(ActionTier.OBSERVE, autonomous=True)
        assert may_execute(ActionTier.DRAFT, autonomous=True)
        assert not may_execute(ActionTier.OBSERVE, autonomous=False)
        assert may_execute(ActionTier.OBSERVE, autonomous=False, always_execute=True)


class _FakeHandler:
    @staticmethod
    async def handle(action, user, db):
        action["status"] = "executed"
        action["result"] = "handled"
        return action


class TestExecutorEnforcement:
    @pytest.fixture(autouse=True)
    def _patch_handlers(self, monkeypatch):
        async def fake_get_handler(action_type):
            return _FakeHandler

        monkeypatch.setattr(
            "app.agents.action_executor.get_handler_for_action", fake_get_handler
        )

    async def _run(self, actions, **kwargs):
        from app.agents.action_executor import ActionExecutor

        return await ActionExecutor.execute_actions(actions, user=None, db=None, **kwargs)

    @pytest.mark.asyncio
    async def test_a3_blocked_even_autonomous_and_approved(self):
        [result] = await self._run(
            [{"id": "1", "type": "reject_candidate"}],
            autonomous=True, approved=True,
        )
        assert result["status"] == "blocked"
        assert result["tier"] == "A3"

    @pytest.mark.asyncio
    async def test_a2_send_pends_without_approval(self):
        [result] = await self._run(
            [{"id": "2", "type": "send"}], autonomous=True,
        )
        assert result["status"] == "pending"
        assert result["tier"] == "A2"

    @pytest.mark.asyncio
    async def test_a2_send_executes_with_context_approval(self):
        [result] = await self._run(
            [{"id": "3", "type": "send"}], autonomous=True, approved=True,
        )
        assert result["status"] == "executed"

    @pytest.mark.asyncio
    async def test_a2_send_executes_with_action_approval(self):
        [result] = await self._run(
            [{"id": "4", "type": "send", "approved": True}], autonomous=True,
        )
        assert result["status"] == "executed"

    @pytest.mark.asyncio
    async def test_a0_rank_executes_autonomously_pends_manually(self):
        [auto] = await self._run([{"id": "5", "type": "rank"}], autonomous=True)
        assert auto["status"] == "executed"
        [manual] = await self._run([{"id": "6", "type": "rank"}], autonomous=False)
        assert manual["status"] == "pending"

    @pytest.mark.asyncio
    async def test_clarify_still_always_executes(self):
        [result] = await self._run([{"id": "7", "type": "clarify"}], autonomous=False)
        assert result["status"] == "executed"

    @pytest.mark.asyncio
    async def test_unknown_type_fails_closed(self):
        [result] = await self._run(
            [{"id": "8", "type": "brand_new_action"}], autonomous=True,
        )
        assert result["status"] == "pending"
        assert result["tier"] == "A2"
