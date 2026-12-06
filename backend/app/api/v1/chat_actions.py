"""Endpoints for action confirmation and execution in manual mode."""
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.action_executor import ActionExecutor
from app.agents.agent_tools import tools_for_role
from app.agents.authority import classify_action_type, ActionTier
from app.database import get_session
from app.deps import get_current_user
from app.models.chat import ChatMessage, ChatSession
from app.models.user import User
from app.services.pending_action_service import PendingActionService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat/actions", tags=["chat"])


class ActionConfirmation(BaseModel):
    """Confirmation for an action."""

    message_id: str
    action_id: str
    confirmed: bool
    notes: Optional[str] = None


class ActionConfirmationResponse(BaseModel):
    """Response after confirming an action."""

    action_id: str
    status: str
    result: Optional[dict] = None
    executed_at: Optional[str] = None


@router.post("/confirm", response_model=ActionConfirmationResponse)
async def confirm_action(
    confirmation: ActionConfirmation,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Confirm or reject a pending action from agent response.

    When an agent generates an action in manual mode (not autonomous),
    the action is marked as "pending" and user must confirm/reject.
    This endpoint processes that confirmation.
    """
    try:
        # Load the chat message containing the action
        stmt = select(ChatMessage).where(ChatMessage.id == UUID(confirmation.message_id))
        result = await db.execute(stmt)
        message = result.scalar_one_or_none()

        if not message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Message not found",
            )

        # Verify user owns this message (ChatMessage has no relationship to the
        # session, so look it up explicitly rather than via a lazy attribute).
        session = await db.get(ChatSession, message.session_id)
        if not session or session.user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized",
            )

        # Find the action in message.actions_taken
        actions = message.actions_taken or []
        action = next((a for a in actions if a.get("id") == confirmation.action_id), None)

        if not action:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Action not found in message",
            )

        if confirmation.confirmed:
            # Re-check role authorization at execution time — the tool scoping
            # applied when the action was generated is not sufficient on its own
            # (the stored action could be confirmed by a user whose role no
            # longer permits it). Deny if the action type isn't in the user's
            # current toolset.
            allowed_types = {t["name"] for t in tools_for_role(user.role)}
            if action.get("type") not in allowed_types:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Your role may not execute '{action.get('type')}' actions",
                )

            # Classify action tier
            action_type = action.get("type", "unknown")
            tier = classify_action_type(action_type)

            # For A2 actions, store as pending_action instead of immediate execution
            if tier == ActionTier.ACT:
                logger.info(
                    "Storing A2 action as pending",
                    extra={
                        "action_id": confirmation.action_id,
                        "user_id": str(user.id),
                        "action_type": action_type,
                    },
                )

                if not user.company_id:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="User must belong to a company to perform A2 actions",
                    )

                try:
                    # Store as pending_action with status=pending
                    pending_action = await PendingActionService.create_pending_action(
                        tenant_id=user.company_id,
                        action_type=action_type,
                        tier=tier.value,
                        payload=action,  # Store the entire action as payload
                        created_by_id=user.id,
                        db=db,
                    )
                    await db.commit()

                    # Update the chat message to reflect pending status
                    for a in actions:
                        if a.get("id") == confirmation.action_id:
                            a["status"] = "pending"
                            a["pending_action_id"] = str(pending_action.id)
                    from sqlalchemy.orm.attributes import flag_modified
                    flag_modified(message, "actions_taken")
                    await db.commit()

                    return {
                        "action_id": confirmation.action_id,
                        "status": "pending",
                        "result": {
                            "pending_action_id": str(pending_action.id),
                            "message": "Action stored for approval. Use /chat/actions/approve to approve or /chat/actions/reject to reject.",
                        },
                    }
                except Exception as e:
                    logger.error(f"Failed to store pending action: {e}")
                    await db.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Failed to store pending action",
                    )

            # For A0/A1 actions, execute immediately
            else:
                logger.info(
                    "Executing confirmed action",
                    extra={
                        "action_id": confirmation.action_id,
                        "user_id": str(user.id),
                    },
                )

                # Tag the action with its origin session so a durable plan records
                # where it came from (used by the plan-status endpoints).
                action["session_id"] = str(message.session_id)

                # Execute the action
                executed = await ActionExecutor.execute_actions(
                    [action],
                    user,
                    db,
                    autonomous=True,  # Execute it now
                    approved=True,  # The user confirmed this action in chat
                )

                # Persist the new action status back onto the stored message so the
                # confirm flow is idempotent and the UI reflects the outcome.
                new_status = executed[0].get("status") if executed else "failed"
                for a in actions:
                    if a.get("id") == confirmation.action_id:
                        a["status"] = new_status
                        a["result"] = executed[0].get("result") if executed else None
                from sqlalchemy.orm.attributes import flag_modified
                flag_modified(message, "actions_taken")
                await db.commit()

                if new_status == "completed":
                    return {
                        "action_id": confirmation.action_id,
                        "status": "executed",
                        "result": executed[0].get("result"),
                        "executed_at": executed[0].get("executed_at"),
                    }
                else:
                    return {
                        "action_id": confirmation.action_id,
                        "status": "failed",
                        "result": executed[0].get("result") if executed else None,
                    }

        else:
            # Reject the action
            logger.info(
                "Action rejected by user",
                extra={
                    "action_id": confirmation.action_id,
                    "user_id": str(user.id),
                    "notes": confirmation.notes,
                },
            )

            return {
                "action_id": confirmation.action_id,
                "status": "rejected",
                "result": {"reason": confirmation.notes or "User rejected action"},
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to confirm action: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process action confirmation",
        )


@router.post("/approve", response_model=dict)
async def approve_action(
    action_id: UUID,
    payload_edits: Optional[dict] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Approve a pending action from the pending_actions table.

    If payload_edits provided:
    - Payload is merged with edits, payload_version incremented, status set to pending

    If no edits:
    - Status set to approved, approved_by_id and approved_at recorded
    - Dispatch A2 actions through ActionExecutor for immediate execution (execute-on-approval)

    For A2 outreach actions, execution happens immediately after approval is recorded.
    If execution fails (channel error), action remains approved-and-unexecuted for retry.
    """
    try:
        if not user.company_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must belong to a company",
            )

        # Verify user's company owns this action
        from app.models.pending_action import PendingAction
        stmt = select(PendingAction).where(PendingAction.id == action_id)
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Action not found",
            )

        if action.tenant_id != user.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized: action belongs to different company",
            )

        try:
            # Approve the action (or edit + set back to pending)
            updated_action = await PendingActionService.approve_action(
                action_id=action_id,
                approved_by_id=user.id,
                payload_edits=payload_edits,
                tenant_id=user.company_id,
                db=db,
            )
            await db.commit()

            # If no edits were made, approval is finalized and we should execute A2 actions
            if not payload_edits and updated_action.status.value == "approved":
                # Dispatch through ActionExecutor for A2+ execution
                # Build action dict for executor with pending_action_id in context
                executor_action = {
                    "id": str(updated_action.id),
                    "type": updated_action.action_type,
                    "description": f"{updated_action.action_type} action (pending_action_id={updated_action.id})",
                    "parameters": updated_action.payload.get("parameters", updated_action.payload),
                    "context": {
                        "pending_action_id": str(updated_action.id),
                    },
                }

                try:
                    logger.info(
                        "Dispatching A2 action for execution on approval",
                        extra={
                            "pending_action_id": str(updated_action.id),
                            "action_type": updated_action.action_type,
                            "user_id": str(user.id),
                        },
                    )
                    # Execute through ActionExecutor with approved=True
                    executed = await ActionExecutor.execute_actions(
                        [executor_action],
                        user,
                        db,
                        autonomous=True,
                        approved=True,
                    )

                    # Return execution result alongside approval
                    exec_result = executed[0] if executed else {}
                    return {
                        "action_id": str(updated_action.id),
                        "status": updated_action.status.value,
                        "payload_version": updated_action.payload_version,
                        "execution": {
                            "status": exec_result.get("status"),
                            "result": exec_result.get("result"),
                        },
                    }

                except Exception as exec_err:
                    logger.error(
                        f"Execution on approval failed: {exec_err}",
                        extra={
                            "pending_action_id": str(updated_action.id),
                            "action_type": updated_action.action_type,
                        },
                    )
                    # Approval succeeded but execution failed; return both states
                    return {
                        "action_id": str(updated_action.id),
                        "status": updated_action.status.value,
                        "payload_version": updated_action.payload_version,
                        "execution": {
                            "status": "failed",
                            "result": {"error": f"Execution failed: {str(exec_err)}"},
                        },
                    }

            # Edited mode: payload was edited and status reset to pending
            return {
                "action_id": str(updated_action.id),
                "status": updated_action.status.value,
                "payload_version": updated_action.payload_version,
            }

        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to approve action: {e}")
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to approve action",
        )


@router.post("/reject", response_model=dict)
async def reject_action(
    action_id: UUID,
    reason: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Reject a pending action from the pending_actions table."""
    try:
        if not user.company_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must belong to a company",
            )

        # Verify user's company owns this action
        from app.models.pending_action import PendingAction
        stmt = select(PendingAction).where(PendingAction.id == action_id)
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Action not found",
            )

        if action.tenant_id != user.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized: action belongs to different company",
            )

        try:
            updated_action = await PendingActionService.reject_action(
                action_id=action_id,
                rejected_by_id=user.id,
                reason=reason,
                tenant_id=user.company_id,
                db=db,
            )
            await db.commit()

            return {
                "action_id": str(updated_action.id),
                "status": updated_action.status.value,
                "reason": updated_action.rejection_reason or "",
            }
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reject action: {e}")
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reject action",
        )


@router.post("/edit-and-reapprove", response_model=dict)
async def edit_and_reapprove_action(
    action_id: UUID,
    edits: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> dict:
    """Edit and immediately re-approve a pending action."""
    try:
        if not user.company_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must belong to a company",
            )

        from app.models.pending_action import PendingAction
        stmt = select(PendingAction).where(PendingAction.id == action_id)
        result = await db.execute(stmt)
        action = result.scalar_one_or_none()

        if not action:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Action not found",
            )

        if action.tenant_id != user.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized: action belongs to different company",
            )

        try:
            # First edit (payload_edits provided, sets status back to pending)
            await PendingActionService.approve_action(
                action_id=action_id,
                approved_by_id=user.id,
                payload_edits=edits.get("payload", {}),
                tenant_id=user.company_id,
                db=db,
            )
            # Reload
            await db.refresh(action)

            # Then approve (no edits, sets status to approved)
            final_action = await PendingActionService.approve_action(
                action_id=action_id,
                approved_by_id=user.id,
                payload_edits=None,
                tenant_id=user.company_id,
                db=db,
            )
            await db.commit()

            return {
                "action_id": str(final_action.id),
                "status": final_action.status.value,
                "payload_version": final_action.payload_version,
            }
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(e),
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to edit and reapprove action: {e}")
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to edit and reapprove action",
        )


@router.get("/pending-actions")
async def list_company_pending_actions(
    status_filter: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> list:
    """List the caller company's pending-action queue (Phase 5 store).

    Distinct from the legacy /pending endpoint, which lists pending actions
    embedded in chat messages for one chat session.
    """
    if not user.company_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must belong to a company",
        )
    actions = await PendingActionService.list_pending_for_tenant(
        tenant_id=user.company_id,
        status=status_filter,
        db=db,
    )
    return [
        {
            "id": str(a.id),
            "action_type": a.action_type,
            "tier": a.tier,
            "status": a.status.value if hasattr(a.status, "value") else str(a.status),
            "payload": a.payload,
            "payload_version": a.payload_version,
            "created_at": a.created_at.isoformat() if getattr(a, "created_at", None) else None,
            "approved_by_id": str(a.approved_by_id) if getattr(a, "approved_by_id", None) else None,
            "approved_at": a.approved_at.isoformat() if getattr(a, "approved_at", None) else None,
        }
        for a in actions
    ]


@router.get("/pending")
async def get_pending_actions_chat(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> list[dict]:
    """Get all pending actions in a chat session that need user confirmation.

    Useful for building a separate action queue UI.
    """
    try:
        from app.models.chat import ChatSession

        # Load session
        session = await db.get(ChatSession, UUID(session_id))
        if not session or session.user_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized",
            )

        # Find all messages with pending actions
        stmt = select(ChatMessage).where(
            ChatMessage.session_id == UUID(session_id)
        )
        result = await db.execute(stmt)
        messages = result.scalars().all()

        pending = []
        for message in messages:
            actions = message.actions_taken or []
            for action in actions:
                if action.get("status") == "pending" and not action.get("autonomous_mode"):
                    pending.append({
                        "message_id": str(message.id),
                        "action_id": action.get("id"),
                        "type": action.get("type"),
                        "description": action.get("description"),
                        "created_at": message.created_at.isoformat() if message.created_at else None,
                    })

        return pending

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get pending actions: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get pending actions",
        )
