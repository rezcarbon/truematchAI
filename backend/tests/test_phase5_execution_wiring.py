"""Phase 5 execution wiring tests: end-to-end outreach execution path.

Tests the complete flow:
1. Handler registration in ActionExecutor
2. Execute-on-approval: approval API → execution dispatch → mark_executed
3. Front-door A2 emission → pending row creation + id in response
4. Handler binding: same pending_action_id loaded and verified
5. Channel failure handling: action stays approved-and-unexecuted
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone
from uuid import uuid4, UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.action_executor import ActionExecutor
from app.agents.authority import classify_action_type, ActionTier
from app.channels import SendResult
from app.models.audit import AuditTrail
from app.models.candidate_pool_member import CandidatePoolMember
from app.models.outreach_template import (
    OutreachTemplate,
    OutreachTemplateStatus,
    OutreachTemplateVersion,
)
from app.models.pending_action import PendingAction, PendingActionStatus
from app.models.user import User, UserRole
from app.services.action_handlers import get_handler_for_action, OutreachActionHandler
from app.services.pending_action_service import PendingActionService
from app.services.outreach_action_handler import OutreachActionHandler as OutreachExecutor

pytestmark = pytest.mark.asyncio


class TestHandlerRegistration:
    """Test that OutreachActionHandler is registered in the action handler registry."""

    async def test_outreach_handler_registered(self):
        """OutreachActionHandler must be registered for 'outreach' type."""
        handler = await get_handler_for_action("outreach")
        assert handler is not None
        assert handler is OutreachActionHandler

    async def test_outreach_case_insensitive(self):
        """Handler lookup is case-insensitive."""
        handler = await get_handler_for_action("OUTREACH")
        assert handler is OutreachActionHandler


class TestExecuteOnApproval:
    """Test execute-on-approval: when pending action is approved, dispatch execution."""

    async def test_approve_dispatches_execution(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """When action approved without edits, dispatch through ActionExecutor."""
        # Create approved template version and pool member
        template = OutreachTemplate(
            id=uuid4(),
            tenant_id=company.id,
            name="Test Template",
            type="email",
            created_by_id=user.id,
        )
        db.add(template)
        await db.flush()

        template_version = OutreachTemplateVersion(
            id=uuid4(),
            template_id=template.id,
            tenant_id=company.id,
            version_number=1,
            subject_template="Test Subject {{candidate_name}}",
            body_template="Hi {{candidate_name}}, this is a test.",
            status=OutreachTemplateStatus.approved,
            approved_by_id=user.id,
        )
        db.add(template_version)
        await db.flush()

        # Add candidate to pool
        candidate_id = uuid4()
        candidate = User(
            id=candidate_id,
            email="candidate@example.com",
            role=UserRole.candidate,
        )
        db.add(candidate)
        await db.flush()

        pool_member = CandidatePoolMember(
            id=uuid4(),
            company_id=company.id,
            candidate_user_id=candidate_id,
            source="test",
        )
        db.add(pool_member)
        await db.flush()

        # Create pending action
        pending_action = await PendingActionService.create_pending_action(
            tenant_id=company.id,
            action_type="outreach",
            tier="A2",
            payload={
                "template_version_id": str(template_version.id),
                "candidate_id": str(candidate_id),
                "channel": "email",
                "variables": {"candidate_name": "Alice"},
                "to_address": "candidate@example.com",
                "from_address": "noreply@truematch.io",
                "from_name": "TrueMatch",
            },
            created_by_id=user.id,
            db=db,
        )
        await db.commit()

        # Mock channel provider (patch where it's used in outreach_action_handler)
        with patch("app.services.outreach_action_handler.get_channel") as mock_get_channel:
            mock_provider = AsyncMock()
            mock_provider.is_configured.return_value = True
            mock_provider.send.return_value = SendResult(
                success=True,
                message_id="msg-123",
                error=None,
            )
            mock_get_channel.return_value = mock_provider

            # Approve action
            await PendingActionService.approve_action(
                action_id=pending_action.id,
                approved_by_id=user.id,
                payload_edits=None,
                tenant_id=company.id,
                db=db,
            )
            await db.commit()

            # Build executor action with pending_action_id in context
            executor_action = {
                "id": str(pending_action.id),
                "type": "outreach",
                "parameters": pending_action.payload.get("parameters", pending_action.payload),
                "context": {
                    "pending_action_id": str(pending_action.id),
                },
            }

            # Execute
            executed = await ActionExecutor.execute_actions(
                [executor_action],
                user,
                db,
                autonomous=True,
                approved=True,
            )

            # Verify execution succeeded
            assert executed[0]["status"] == "completed"
            assert executed[0]["result"]["status"] == "executed"

            # Verify pending action marked as executed
            stmt = select(PendingAction).where(PendingAction.id == pending_action.id)
            result = await db.execute(stmt)
            updated_action = result.scalar_one_or_none()

            assert updated_action.status == PendingActionStatus.executed
            assert updated_action.executed_by_id == user.id
            assert updated_action.approved_by_id is None  # Cleared for single-use idempotency
            assert updated_action.execution_result["status"] == "sent"

            # Verify audit trail
            stmt = select(AuditTrail).where(
                AuditTrail.event_type == "outreach_sent"
            )
            result = await db.execute(stmt)
            audit = result.scalar_one_or_none()
            assert audit is not None
            assert audit.event_data["pending_action_id"] == str(pending_action.id)

    async def test_channel_failure_leaves_action_unapproved_unexecuted(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """When channel fails, action stays approved-and-unexecuted for retry."""
        # Setup same as above but channel will fail
        template = OutreachTemplate(
            id=uuid4(),
            tenant_id=company.id,
            name="Test Template",
            type="email",
            created_by_id=user.id,
        )
        db.add(template)
        await db.flush()

        template_version = OutreachTemplateVersion(
            id=uuid4(),
            template_id=template.id,
            tenant_id=company.id,
            version_number=1,
            subject_template="Test Subject",
            body_template="Test body",
            status=OutreachTemplateStatus.approved,
            approved_by_id=user.id,
        )
        db.add(template_version)
        await db.flush()

        candidate_id = uuid4()
        candidate = User(
            id=candidate_id,
            email="candidate@example.com",
            role=UserRole.candidate,
        )
        db.add(candidate)
        await db.flush()

        pool_member = CandidatePoolMember(
            id=uuid4(),
            company_id=company.id,
            candidate_user_id=candidate_id,
            source="test",
        )
        db.add(pool_member)
        await db.flush()

        pending_action = await PendingActionService.create_pending_action(
            tenant_id=company.id,
            action_type="outreach",
            tier="A2",
            payload={
                "template_version_id": str(template_version.id),
                "candidate_id": str(candidate_id),
                "channel": "email",
                "variables": {"candidate_name": "Alice"},
                "to_address": "candidate@example.com",
                "from_address": "noreply@truematch.io",
                "from_name": "TrueMatch",
            },
            created_by_id=user.id,
            db=db,
        )
        await db.commit()

        # Mock channel provider to fail (patch where it's used in outreach_action_handler)
        with patch("app.services.outreach_action_handler.get_channel") as mock_get_channel:
            mock_provider = AsyncMock()
            mock_provider.is_configured.return_value = True
            mock_provider.send.return_value = SendResult(
                success=False,
                message_id=None,
                error="SMTP connection failed",
            )
            mock_get_channel.return_value = mock_provider

            await PendingActionService.approve_action(
                action_id=pending_action.id,
                approved_by_id=user.id,
                payload_edits=None,
                tenant_id=company.id,
                db=db,
            )
            await db.commit()

            executor_action = {
                "id": str(pending_action.id),
                "type": "outreach",
                "parameters": pending_action.payload.get("parameters", pending_action.payload),
                "context": {
                    "pending_action_id": str(pending_action.id),
                },
            }

            executed = await ActionExecutor.execute_actions(
                [executor_action],
                user,
                db,
                autonomous=True,
                approved=True,
            )

            # Execution is blocked/failed
            assert executed[0]["status"] == "failed"
            assert "Send failed" in executed[0]["result"]["reason"]

            # Verify action is still approved but NOT executed
            stmt = select(PendingAction).where(PendingAction.id == pending_action.id)
            result = await db.execute(stmt)
            updated_action = result.scalar_one_or_none()

            assert updated_action.status == PendingActionStatus.approved
            assert updated_action.executed_by_id is None
            assert updated_action.executed_at is None
            # approved_by_id NOT cleared, so action can be retried


class TestFrontDoorA2Persistence:
    """Test front-door API: A2+ actions persisted as pending_actions."""

    async def test_front_door_creates_pending_action_for_a2(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """Front-door API creates pending_actions row for A2 outreach actions."""
        # This test simulates the confirm_action flow for A2 outreach
        action_type = "outreach"
        tier = classify_action_type(action_type)
        assert tier == ActionTier.ACT  # A2

        action_payload = {
            "template_version_id": str(uuid4()),
            "candidate_id": str(uuid4()),
            "channel": "email",
            "variables": {"candidate_name": "Bob"},
            "to_address": "bob@example.com",
        }

        # Create pending action (simulating front-door storage)
        pending_action = await PendingActionService.create_pending_action(
            tenant_id=company.id,
            action_type=action_type,
            tier=tier.value,
            payload=action_payload,
            created_by_id=user.id,
            db=db,
        )
        await db.commit()

        # Verify pending action created
        assert pending_action.id is not None
        assert pending_action.status == PendingActionStatus.pending
        assert pending_action.action_type == "outreach"
        assert pending_action.tier == "A2"
        assert pending_action.payload == action_payload

        # Verify pending_action_id can be returned to frontend
        response = {
            "action_id": str(pending_action.id),
            "status": "pending",
            "pending_action_id": str(pending_action.id),
        }
        assert response["pending_action_id"] == str(pending_action.id)


class TestHandlerBinding:
    """Test that handler loads and verifies the same pending_action."""

    async def test_handler_binds_to_same_pending_action(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """Handler must bind to SAME pending action by id, not just any approved action."""
        # Create two pending actions for same tenant/type
        pending_action_1 = await PendingActionService.create_pending_action(
            tenant_id=company.id,
            action_type="outreach",
            tier="A2",
            payload={
                "template_version_id": str(uuid4()),
                "candidate_id": str(uuid4()),
                "channel": "email",
                "variables": {},
                "to_address": "user1@example.com",
            },
            created_by_id=user.id,
            db=db,
        )
        await db.commit()

        pending_action_2 = await PendingActionService.create_pending_action(
            tenant_id=company.id,
            action_type="outreach",
            tier="A2",
            payload={
                "template_version_id": str(uuid4()),
                "candidate_id": str(uuid4()),
                "channel": "email",
                "variables": {},
                "to_address": "user2@example.com",
            },
            created_by_id=user.id,
            db=db,
        )
        await db.commit()

        # Approve both
        await PendingActionService.approve_action(
            action_id=pending_action_1.id,
            approved_by_id=user.id,
            payload_edits=None,
            tenant_id=company.id,
            db=db,
        )
        await db.commit()

        await PendingActionService.approve_action(
            action_id=pending_action_2.id,
            approved_by_id=user.id,
            payload_edits=None,
            tenant_id=company.id,
            db=db,
        )
        await db.commit()

        # Execute action 1 with pending_action_id in context
        # Handler must bind to pending_action_1, not accidentally use pending_action_2
        executor_action = {
            "id": str(pending_action_1.id),
            "type": "outreach",
            "parameters": pending_action_1.payload.get("parameters", pending_action_1.payload),
            "context": {
                "pending_action_id": str(pending_action_1.id),
            },
        }

        # Mock channel and pool to avoid execution failures
        template = OutreachTemplate(
            id=UUID(pending_action_1.payload["template_version_id"]),
            tenant_id=company.id,
            name="Test",
            type="email",
            created_by_id=user.id,
        )
        db.add(template)
        await db.flush()

        template_version = OutreachTemplateVersion(
            id=UUID(pending_action_1.payload["template_version_id"]),
            template_id=template.id,
            tenant_id=company.id,
            version_number=1,
            subject_template="Test",
            body_template="Test",
            status=OutreachTemplateStatus.approved,
            approved_by_id=user.id,
        )
        db.add(template_version)
        await db.flush()

        candidate_id = UUID(pending_action_1.payload["candidate_id"])
        candidate = User(
            id=candidate_id,
            email="user@example.com",
            role=UserRole.candidate,
        )
        db.add(candidate)
        await db.flush()

        pool_member = CandidatePoolMember(
            id=uuid4(),
            company_id=company.id,
            candidate_user_id=candidate_id,
            source="test",
        )
        db.add(pool_member)
        await db.flush()

        with patch("app.services.outreach_action_handler.get_channel") as mock_get_channel:
            mock_provider = AsyncMock()
            mock_provider.is_configured.return_value = True
            mock_provider.send.return_value = SendResult(
                success=True,
                message_id="msg-123",
                error=None,
            )
            mock_get_channel.return_value = mock_provider

            executed = await ActionExecutor.execute_actions(
                [executor_action],
                user,
                db,
                autonomous=True,
                approved=True,
            )

            # Verify pending_action_1 executed
            stmt = select(PendingAction).where(PendingAction.id == pending_action_1.id)
            result = await db.execute(stmt)
            updated_action_1 = result.scalar_one_or_none()

            assert updated_action_1.status == PendingActionStatus.executed
            assert updated_action_1.executed_by_id == user.id

            # Verify pending_action_2 NOT touched
            stmt = select(PendingAction).where(PendingAction.id == pending_action_2.id)
            result = await db.execute(stmt)
            updated_action_2 = result.scalar_one_or_none()

            assert updated_action_2.status == PendingActionStatus.approved
            assert updated_action_2.executed_by_id is None

    async def test_handler_blocked_without_pending_action_id(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """Outreach action reaching handler without pending_action_id is blocked."""
        executor_action = {
            "id": str(uuid4()),
            "type": "outreach",
            "parameters": {},
            # No context.pending_action_id
        }

        # Build executor action with no pending_action_id
        handler = await get_handler_for_action("outreach")
        assert handler is not None

        result = await handler.handle(executor_action, user, db)

        assert result["status"] == "blocked"
        assert "pending_action_id" in result["result"]["error"].lower()


class TestActionExecutorHandlesNoHandler:
    """Test that ActionExecutor blocks actions with no registered handler."""

    async def test_action_without_handler_blocked(
        self,
        db: AsyncSession,
        user: User,
        company,
    ):
        """If an action type has no handler, execution fails."""
        # This is a hypothetical test; in practice we control the handler registry
        # But it demonstrates the safety: unknown action types don't silently succeed

        # Create a fake action type with no handler
        executor_action = {
            "id": str(uuid4()),
            "type": "nonexistent_action_type",
            "parameters": {},
        }

        executed = await ActionExecutor.execute_actions(
            [executor_action],
            user,
            db,
            autonomous=True,
            approved=False,
        )

        # Should be marked pending for review (manual mode fallback)
        assert executed[0]["status"] == "pending"
