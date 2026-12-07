"""Tests for single-use approval enforcement in pending actions."""
import pytest
from uuid import uuid4

from app.models.pending_action import PendingAction, PendingActionStatus
from app.services.pending_action_service import PendingActionService


@pytest.mark.asyncio
async def test_second_approve_fails_after_execution(db, company, user, approver):
    """Test that approving twice (after execution) fails."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"template_id": str(uuid4())},
        created_by_id=user.id,
        db=db,
    )

    # First approve
    approved = await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits=None,
        tenant_id=company.id,
        db=db,
    )
    assert approved.status == PendingActionStatus.approved

    # Execute
    executed = await PendingActionService.mark_executed(
        action_id=action.id,
        executed_by_id=user.id,
        execution_result={"status": "sent"},
        tenant_id=company.id,
        db=db,
    )
    assert executed.status == PendingActionStatus.executed
    assert executed.approved_by_id is None  # Approval cleared

    # Try to approve again (should fail)
    with pytest.raises(ValueError, match="Cannot execute action in status"):
        await PendingActionService.mark_executed(
            action_id=action.id,
            executed_by_id=user.id,
            execution_result={"status": "resent"},
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_approve_after_reject_fails(db, company, user, approver):
    """Test that approving after rejection fails."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={},
        created_by_id=user.id,
        db=db,
    )

    # Reject
    rejected = await PendingActionService.reject_action(
        action_id=action.id,
        rejected_by_id=approver.id,
        reason="Bad template",
        tenant_id=company.id,
        db=db,
    )
    assert rejected.status == PendingActionStatus.rejected

    # Try to approve (should fail)
    with pytest.raises(ValueError, match="Cannot approve rejected action"):
        await PendingActionService.approve_action(
            action_id=action.id,
            approved_by_id=approver.id,
            payload_edits=None,
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_edit_after_rejection_requires_new_action(db, company, user, approver):
    """Test that editing a rejected action doesn't work (must create new action)."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"subject": "Original"},
        created_by_id=user.id,
        db=db,
    )

    # Reject
    await PendingActionService.reject_action(
        action_id=action.id,
        rejected_by_id=approver.id,
        reason="Bad template",
        tenant_id=company.id,
        db=db,
    )

    # Try to edit (should fail)
    with pytest.raises(ValueError, match="Cannot approve rejected action"):
        await PendingActionService.approve_action(
            action_id=action.id,
            approved_by_id=approver.id,
            payload_edits={"subject": "New subject"},
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_approval_state_after_edit(db, company, user, approver):
    """Test that editing an action requires re-approval."""
    action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={"subject": "Original"},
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

    # Reload and verify approved
    action = await db.get(PendingAction, action.id)
    assert action.status == PendingActionStatus.approved
    assert action.approved_by_id == approver.id

    # Edit (goes back to pending)
    edited = await PendingActionService.approve_action(
        action_id=action.id,
        approved_by_id=approver.id,
        payload_edits={"subject": "New"},
        tenant_id=company.id,
        db=db,
    )
    assert edited.status == PendingActionStatus.pending
    assert edited.payload_version == 2
    assert edited.approved_by_id is None  # Approval requirement reset

    # Verify we need to approve again
    with pytest.raises(ValueError, match="Cannot execute action in status"):
        await PendingActionService.mark_executed(
            action_id=action.id,
            executed_by_id=user.id,
            execution_result={},
            tenant_id=company.id,
            db=db,
        )
