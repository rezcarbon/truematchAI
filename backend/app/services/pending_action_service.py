"""Service layer for pending action operations."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditTrail
from app.models.pending_action import PendingAction, PendingActionStatus
from app.models.user import User

logger = logging.getLogger(__name__)


class PendingActionService:
    """Service for managing pending actions."""

    @staticmethod
    async def create_pending_action(
        tenant_id: UUID,
        action_type: str,
        tier: str,
        payload: dict,
        created_by_id: UUID,
        db: AsyncSession,
    ) -> PendingAction:
        """Create a new pending action from a confirmed chat action.

        Args:
            tenant_id: Company/tenant ID
            action_type: Type of action (e.g., 'outreach')
            tier: Authority tier (e.g., 'A2')
            payload: Action payload (immutable until edited)
            created_by_id: User who created this action
            db: Database session

        Returns:
            Created PendingAction record
        """
        # Set expiry to 30 days from now
        expires_at = datetime.now(timezone.utc) + timedelta(days=30)

        action = PendingAction(
            tenant_id=tenant_id,
            action_type=action_type,
            tier=tier,
            payload=payload,
            payload_version=1,
            status=PendingActionStatus.pending,
            created_by_id=created_by_id,
            expires_at=expires_at,
        )
        db.add(action)
        await db.flush()

        # Audit: pending_action_created
        await PendingActionService._audit_event(
            db,
            "pending_action_created",
            {
                "action_id": str(action.id),
                "action_type": action_type,
                "tier": tier,
                "created_by": str(created_by_id),
            },
            actor_id=created_by_id,
        )

        return action

    @staticmethod
    async def approve_action(
        action_id: UUID,
        approved_by_id: UUID,
        payload_edits: Optional[dict],
        tenant_id: UUID,
        db: AsyncSession,
    ) -> PendingAction:
        """Approve a pending action, optionally with edits.

        If payload_edits is provided:
        - Edit the payload
        - Increment payload_version
        - Set status back to 'pending' (requires re-approval)
        - User must call approve again

        If no edits:
        - Set status to 'approved'
        - Set approved_by_id and approved_at

        Args:
            action_id: ID of pending action to approve
            approved_by_id: User approving the action
            payload_edits: Optional edits to merge into payload
            tenant_id: Company/tenant ID (for authorization)
            db: Database session

        Returns:
            Updated PendingAction record

        Raises:
            ValueError: If action not found, not pending, or cross-tenant
        """
        stmt = select(PendingAction).where(
            and_(
                PendingAction.id == action_id,
                PendingAction.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise ValueError(f"Pending action not found: {action_id}")

        if action.status == PendingActionStatus.rejected:
            raise ValueError(f"Cannot approve rejected action: {action_id}")

        if action.status == PendingActionStatus.executed:
            raise ValueError(f"Cannot approve executed action: {action_id}")

        if action.status == PendingActionStatus.expired:
            raise ValueError(f"Cannot approve expired action: {action_id}")

        if payload_edits:
            # Edit mode: merge edits, increment version, set status back to pending
            action.payload = {**action.payload, **payload_edits}
            action.payload_version += 1
            action.status = PendingActionStatus.pending
            action.approved_by_id = None
            action.approved_at = None
            action.edited_at = datetime.now(timezone.utc)
            action.edited_by_id = approved_by_id
            await db.flush()

            # Audit: pending_action_edited
            await PendingActionService._audit_event(
                db,
                "pending_action_edited",
                {
                    "action_id": str(action.id),
                    "payload_version": action.payload_version,
                    "edited_by": str(approved_by_id),
                    "edits": payload_edits,
                },
                actor_id=approved_by_id,
            )

            return action

        # Approve mode: set approved status
        if action.status not in (PendingActionStatus.pending, PendingActionStatus.approved):
            raise ValueError(f"Cannot approve action in status: {action.status}")

        action.status = PendingActionStatus.approved
        action.approved_by_id = approved_by_id
        action.approved_at = datetime.now(timezone.utc)
        action.approval_requested_at = datetime.now(timezone.utc)
        await db.flush()

        # Audit: pending_action_approved
        await PendingActionService._audit_event(
            db,
            "pending_action_approved",
            {
                "action_id": str(action.id),
                "approved_by": str(approved_by_id),
                "payload_version": action.payload_version,
            },
            actor_id=approved_by_id,
        )

        return action

    @staticmethod
    async def reject_action(
        action_id: UUID,
        rejected_by_id: UUID,
        reason: str,
        tenant_id: UUID,
        db: AsyncSession,
    ) -> PendingAction:
        """Reject a pending action.

        Once rejected, the action cannot be executed; it must be recreated.

        Args:
            action_id: ID of pending action to reject
            rejected_by_id: User rejecting the action
            reason: Reason for rejection
            tenant_id: Company/tenant ID (for authorization)
            db: Database session

        Returns:
            Updated PendingAction record

        Raises:
            ValueError: If action not found, already rejected, or cross-tenant
        """
        stmt = select(PendingAction).where(
            and_(
                PendingAction.id == action_id,
                PendingAction.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise ValueError(f"Pending action not found: {action_id}")

        if action.status == PendingActionStatus.rejected:
            raise ValueError(f"Action already rejected: {action_id}")

        if action.status == PendingActionStatus.executed:
            raise ValueError(f"Cannot reject executed action: {action_id}")

        action.status = PendingActionStatus.rejected
        action.rejected_by_id = rejected_by_id
        action.rejection_at = datetime.now(timezone.utc)
        action.rejection_reason = reason
        await db.flush()

        # Audit: pending_action_rejected
        await PendingActionService._audit_event(
            db,
            "pending_action_rejected",
            {
                "action_id": str(action.id),
                "rejected_by": str(rejected_by_id),
                "reason": reason,
            },
            actor_id=rejected_by_id,
        )

        return action

    @staticmethod
    async def mark_executed(
        action_id: UUID,
        executed_by_id: UUID,
        execution_result: Optional[dict],
        tenant_id: UUID,
        db: AsyncSession,
    ) -> PendingAction:
        """Mark a pending action as executed.

        Clear approved_by_id on execution for single-use idempotency:
        re-execution requires a new approval.

        Args:
            action_id: ID of pending action
            executed_by_id: User executing the action
            execution_result: Result data from execution
            tenant_id: Company/tenant ID (for authorization)
            db: Database session

        Returns:
            Updated PendingAction record

        Raises:
            ValueError: If action not found or not approved
        """
        stmt = select(PendingAction).where(
            and_(
                PendingAction.id == action_id,
                PendingAction.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise ValueError(f"Pending action not found: {action_id}")

        if action.status != PendingActionStatus.approved:
            raise ValueError(f"Cannot execute action in status: {action.status}")

        action.status = PendingActionStatus.executed
        action.executed_by_id = executed_by_id
        action.executed_at = datetime.now(timezone.utc)
        action.execution_result = execution_result
        action.approved_by_id = None  # Clear for single-use idempotency
        await db.flush()

        # Audit: pending_action_executed
        await PendingActionService._audit_event(
            db,
            "pending_action_executed",
            {
                "action_id": str(action.id),
                "executed_by": str(executed_by_id),
                "execution_result": execution_result,
            },
            actor_id=executed_by_id,
        )

        return action

    @staticmethod
    async def list_pending_for_tenant(
        tenant_id: UUID,
        status: Optional[str] = None,
        limit: int = 50,
        db: AsyncSession | None = None,
    ) -> list[PendingAction]:
        """List pending actions for a tenant.

        Args:
            tenant_id: Company/tenant ID
            status: Optional status filter (e.g., 'pending', 'approved')
            limit: Max results to return
            db: Database session

        Returns:
            List of PendingAction records
        """
        conditions = [PendingAction.tenant_id == tenant_id]
        if status:
            conditions.append(PendingAction.status == status)

        stmt = select(PendingAction).where(and_(*conditions)).limit(limit)
        result = await db.execute(stmt)
        return result.scalars().all()

    @staticmethod
    async def _audit_event(
        db: AsyncSession,
        event_type: str,
        event_data: dict,
        actor_id: Optional[UUID] = None,
    ) -> None:
        """Create an audit trail entry.

        Args:
            db: Database session
            event_type: Type of event (e.g., 'pending_action_approved')
            event_data: Event-specific data
            actor_id: User who triggered the event
        """
        audit = AuditTrail(
            event_type=event_type,
            event_data=event_data,
            actor_id=actor_id,
            actor_type="user",
        )
        db.add(audit)
        await db.flush()
