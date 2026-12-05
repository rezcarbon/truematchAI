"""Front door API: conversational role brief intake to candidate ranking."""
from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status, Body, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_db, get_current_user
from app.agents.front_door_orchestrator import FrontDoorOrchestrator
from app.agents.recruiter_agent import RecruiterAgent
from app.agents.action_executor import ActionExecutor
from app.agents.authority import classify_action_type, ActionTier
from app.models.user import User
from app.schemas.front_door import IntakeProgress

logger = logging.getLogger("truematch.front_door_api")

router = APIRouter(prefix="/front-door", tags=["front-door"])


class FrontDoorRequest(BaseModel):
    """Request model for front door chat - primary JSON body contract."""

    message: str


class FrontDoorResponse:
    """Response model for front door chat."""

    def __init__(
        self,
        response: str,
        actions: list[dict[str, Any]],
        progress: IntakeProgress,
    ):
        self.response = response
        self.actions = actions
        self.progress = progress

    def to_dict(self) -> dict[str, Any]:
        return {
            "response": self.response,
            "actions": self.actions,
            "progress": self.progress.model_dump(),
        }


# In-memory store for orchestrators (in production, use session memory from DB)
_orchestrators: dict[str, FrontDoorOrchestrator] = {}


async def _execute_autonomous_actions(
    actions: list[dict[str, Any]],
    user: User,
    db: AsyncSession,
) -> list[dict[str, Any]]:
    """Execute tier A0/A1 actions in autonomous mode; leave A2+ emitted-only.

    Args:
        actions: List of actions from orchestrator
        user: Current user
        db: Database session

    Returns:
        Actions with execution results attached for A0/A1 tiers
    """
    result_actions = []

    for action in actions:
        action_type = action.get("type", "")
        tier = classify_action_type(action_type)
        action["tier"] = tier.value

        # Only execute A0/A1 actions; A2+ remain emitted-only
        if tier in (ActionTier.OBSERVE, ActionTier.DRAFT):
            # Execute in autonomous mode
            executed = await ActionExecutor.execute_actions(
                actions=[action],
                user=user,
                db=db,
                autonomous=True,
                approved=False,
            )
            if executed:
                result_actions.append(executed[0])
            else:
                result_actions.append(action)
        else:
            # A2 and above: keep as-is, never execute
            result_actions.append(action)

    return result_actions


@router.post("/chat/{session_id}")
async def front_door_chat(
    session_id: str,
    request: FrontDoorRequest | None = Body(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    message: str | None = Query(None),
) -> dict[str, Any]:
    """
    Conversational front door: intake role brief → interrogate profile → rank candidates.

    POST /api/v1/front-door/chat/{session_id}

    Primary contract: JSON body
    {
        "message": "user's input"
    }

    Backward compatibility: query parameter ?message=... (deprecated)

    Returns:
    {
        "response": str (conversational text),
        "actions": list[dict] (actions to execute: clarify, analyze, rank, etc.),
        "progress": {
            "stage": str,
            "percent_complete": int,
            "missing_fields": list[str],
            "next_question": str | null
        }
    }
    """
    try:
        # Determine message: prefer request body, fallback to query param
        user_message = None
        if request is not None and request.message:
            user_message = request.message
        elif message:
            user_message = message

        if not user_message:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="message is required"
            )

        # Get or create orchestrator for this session
        if session_id not in _orchestrators:
            _orchestrators[session_id] = FrontDoorOrchestrator()

        orch = _orchestrators[session_id]

        # Create recruiter agent for orchestrator to use
        if not user.company_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must have an associated company to use front door"
            )

        recruiter_agent = RecruiterAgent(db, str(user.company_id))

        # Route to appropriate stage
        actions = []
        response_text = ""

        if orch.current_stage == "intake":
            actions, next_stage = await orch.stage_1_collect_role_brief(user_message, recruiter_agent)
            response_text = "Thanks for sharing that. Let me gather a few more details about the role."
            orch.current_stage = next_stage

        elif orch.current_stage == "interrogation":
            actions, next_stage, profile = await orch.stage_2_interrogate_until_profile(user_message)
            response_text = "Got it. I'm building a profile of the role."
            orch.current_stage = next_stage

        elif orch.current_stage == "ranking":
            if orch.capability_profile:
                actions, _ = orch.stage_3_rank_candidate_pool(orch.capability_profile)
                response_text = "Perfect. Let me rank your candidate pool against this profile."
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No capability profile available for ranking"
                )

        # Execute tier A0/A1 actions in autonomous mode; leave A2+ emitted-only
        actions = await _execute_autonomous_actions(actions, user, db)

        progress = orch.get_progress()

        response = FrontDoorResponse(
            response=response_text,
            actions=actions,
            progress=progress,
        )

        return response.to_dict()

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Front door error for session {session_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error processing front door request"
        )
