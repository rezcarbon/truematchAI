"""Tests for pending action state transitions."""
import pytest
from uuid import uuid4
from datetime import datetime, timezone, timedelta

from app.models.pending_action import PendingAction, PendingActionStatus
from app.services.pending_action_service import PendingActionService


@pytest.mark.asyncio
async def test_create_pending_action(db, company, user):
    """Test creating a pending action."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"template_id": str(uuid4()), "candidate_id": str(uuid4())},
        created_by_id=user.id,
        db=db,
    )

    assert action.id is not None
    assert action.status == PendingActionStatus.pending
    assert action.payload_version == 1
    assert action.created_by_id == user.id
    assert action.tenant_id == company.id
    assert action.expires_at is not None
    # Expiry should be ~30 days from now
    assert (action.expires_at - datetime.now(timezone.utc)).total_seconds() > 29 * 24 * 60 * 60


@pytest.mark.asyncio
async def test_approve_action_without_edits(db, company, user, approver):
    """Test approving a pending action without edits."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"template_id": str(uuid4())},
        created_by_id=user.id,
        db=db,
    )

    approved = await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits=None,
        tenant_id=company.id,
        db=db,
    )

    assert approved.status == PendingActionStatus.approved
    assert approved.approved_by_id == approver.id
    assert approved.approved_at is not None
    assert approved.payload_version == 1


@pytest.mark.asyncio
async def test_approve_action_with_edits(db, company, user, approver):
    """Test approving a pending action with edits (edit mode)."""
    original_payload = {"template_id": str(uuid4()), "subject": "Old subject"}
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload=original_payload,
        created_by_id=user.id,
        db=db,
    )

    # Approve with edits: sets status back to pending and increments version
    edited = await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits={"subject": "New subject"},
        tenant_id=company.id,
        db=db,
    )

    assert edited.status == PendingActionStatus.pending
    assert edited.payload_version == 2
    assert edited.payload["subject"] == "New subject"
    assert edited.approved_by_id is None  # Not approved yet
    assert edited.edited_by_id == approver.id


@pytest.mark.asyncio
async def test_approve_edited_action(db, company, user, approver):
    """Test approving an action after it was edited."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"subject": "Original"},
        created_by_id=user.id,
        db=db,
    )

    # First edit
    await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits={"subject": "Edited"},
        tenant_id=company.id,
        db=db,
    )

    # Reload
    action = await db.get(PendingAction, action.id)

    # Then approve
    approved = await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits=None,
        tenant_id=company.id,
        db=db,
    )

    assert approved.status == PendingActionStatus.approved
    assert approved.payload_version == 2
    assert approved.payload["subject"] == "Edited"


@pytest.mark.asyncio
async def test_reject_action(db, company, user, approver):
    """Test rejecting a pending action."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"template_id": str(uuid4())},
        created_by_id=user.id,
        db=db,
    )

    rejected = await PendingActionService.reject_action(
        action_id=action.id,
        rejected_by_id=approver.id,
        reason="Subject line too generic",
        tenant_id=company.id,
        db=db,
    )

    assert rejected.status == PendingActionStatus.rejected
    assert rejected.rejected_by_id == approver.id
    assert rejected.rejection_reason == "Subject line too generic"
    assert rejected.rejection_at is not None


@pytest.mark.asyncio
async def test_cannot_approve_rejected_action(db, company, user, approver):
    """Test that rejected actions cannot be approved."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    await PendingActionService.reject_action(
        action_id=action.id,
        rejected_by_id=approver.id,
        reason="Rejected",
        tenant_id=company.id,
        db=db,
    )

    with pytest.raises(ValueError, match="Cannot approve rejected action"):
        await PendingActionService.approve_action(
            action_id=action.id,
            approved_by_id=approver.id,
            payload_edits=None,
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_cannot_reject_rejected_action(db, company, user, approver):
    """Test that already-rejected actions cannot be rejected again."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    await PendingActionService.reject_action(
        action_id=action.id,
        rejected_by_id=approver.id,
        reason="First rejection",
        tenant_id=company.id,
        db=db,
    )

    with pytest.raises(ValueError, match="Action already rejected"):
        await PendingActionService.reject_action(
            action_id=action.id,
            rejected_by_id=approver.id,
            reason="Second rejection",
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_mark_executed_clears_approval(db, company, user, approver):
    """Test that executing an action clears its approval (single-use)."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    # Approve
    await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits=None,
        tenant_id=company.id,
        db=db,
    )

    # Execute
    executed = await PendingActionService.mark_executed(
        action_id=action.id,
        executed_by_id=user.id,
        execution_result={"status": "sent", "message_id": "msg123"},
        tenant_id=company.id,
        db=db,
    )

    assert executed.status == PendingActionStatus.executed
    assert executed.approved_by_id is None  # Cleared
    assert executed.executed_by_id == user.id
    assert executed.execution_result == {"status": "sent", "message_id": "msg123"}


@pytest.mark.asyncio
async def test_cannot_execute_non_approved_action(db, company, user, approver):
    """Test that non-approved actions cannot be executed."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    with pytest.raises(ValueError, match="Cannot execute action in status"):
        await PendingActionService.mark_executed(
            action_id=action.id,
            executed_by_id=user.id,
            execution_result={},
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_cannot_execute_already_executed_action(db, company, user, approver):
    """Test that already-executed actions cannot be executed again."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    # Approve then execute
    await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits=None,
        tenant_id=company.id,
        db=db,
    )

    await PendingActionService.mark_executed(
        action_id=action.id,
        executed_by_id=user.id,
        execution_result={},
        tenant_id=company.id,
        db=db,
    )

    with pytest.raises(ValueError, match="Cannot execute action in status"):
        await PendingActionService.mark_executed(
            action_id=action.id,
            executed_by_id=user.id,
            execution_result={},
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_cross_tenant_isolation(db, company, other_company, user, approver):
    """Test that actions cannot be accessed across tenants."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    # Try to approve with wrong tenant_id
    with pytest.raises(ValueError, match="Pending action not found"):
        await PendingActionService.approve_action(
            action_id=action.id,
            approved_by_id=approver.id,
            payload_edits=None,
            tenant_id=other_company.id,  # Wrong company
            db=db,
        )
