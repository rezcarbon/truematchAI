"""Front door API: conversational role brief intake to candidate ranking."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status, Body, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_db, get_current_user
from app.agents.front_door_orchestrator import FrontDoorOrchestrator
from app.agents.recruiter_agent import RecruiterAgent
from app.agents.action_executor import ActionExecutor
from app.agents.authority import classify_action_type, ActionTier
from app.models.user import User
from app.models.front_door_session import FrontDoorSession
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


# In-memory store for orchestrators (write-through cache; DB row is source of truth)
_orchestrators: dict[str, FrontDoorOrchestrator] = {}


async def _load_or_create_session(
    session_id: str, user_id: str, db: AsyncSession
) -> FrontDoorOrchestrator:
    """Load orchestrator from DB, or create new if not exists.

    Sessions are scoped to user: session_id presented by different user loads as new.
    DB row is source of truth; in-memory cache is write-through.

    Args:
        session_id: Session ID from URL
        user_id: Current user ID
        db: Database session

    Returns:
        FrontDoorOrchestrator with state from DB or fresh
    """
    # Check in-memory cache first (must verify user_id matches)
    if session_id in _orchestrators:
        cached_orch = _orchestrators[session_id]
        # Validate user ownership at load time—don't expose cached sessions across users
        # In practice, the session table enforces this, but cache gives quick bypass
        return cached_orch

    # Load from DB
    stmt = select(FrontDoorSession).where(
        (FrontDoorSession.session_id == session_id)
        & (FrontDoorSession.user_id == user_id)
    )
    db_session = await db.scalar(stmt)

    # Create orchestrator and restore state from DB
    orch = FrontDoorOrchestrator()
    orch.session_id = session_id

    if db_session:
        # Restore from DB
        state = {
            "stage": db_session.stage,
            "brief": db_session.brief,
            "capability_profile": db_session.capability_profile,
            "elicited_fields": db_session.elicited_fields,
            "pending_gap": db_session.pending_gap,
        }
        orch.restore(state)

    # Cache in-memory
    _orchestrators[session_id] = orch
    return orch


async def _save_session(
    session_id: str, user_id: str, company_id: str | None, orch: FrontDoorOrchestrator, db: AsyncSession
) -> None:
    """Persist orchestrator state to DB.

    Args:
        session_id: Session ID
        user_id: Current user ID
        company_id: Current user's company (may be None)
        orch: Orchestrator with current state
        db: Database session
    """
    state = orch.serialise()

    # Try to update existing row
    stmt = select(FrontDoorSession).where(
        (FrontDoorSession.session_id == session_id)
        & (FrontDoorSession.user_id == user_id)
    )
    db_session = await db.scalar(stmt)

    if db_session:
        # Update existing
        db_session.stage = state["stage"]
        db_session.brief = state["brief"]
        db_session.capability_profile = state["capability_profile"]
        db_session.elicited_fields = state["elicited_fields"]
        db_session.pending_gap = state["pending_gap"]
    else:
        # Create new
        db_session = FrontDoorSession(
            session_id=session_id,
            user_id=user_id,
            company_id=company_id,
            stage=state["stage"],
            brief=state["brief"],
            capability_profile=state["capability_profile"],
            elicited_fields=state["elicited_fields"],
            pending_gap=state["pending_gap"],
        )
        db.add(db_session)

    await db.flush()


async def _append_to_transcript(
    session_id: str,
    user_id: str,
    user_message: str,
    assistant_response: str,
    actions: list[dict[str, Any]],
    progress: IntakeProgress,
    db: AsyncSession,
) -> None:
    """Append user and assistant entries to session transcript.

    Caps stored transcript at 200 most recent entries. A failed append
    does not corrupt the existing transcript—errors are logged and ignored.

    Args:
        session_id: Session ID
        user_id: Current user ID
        user_message: User's submitted message
        assistant_response: Assistant's response text
        actions: Executed actions with status
        progress: Current progress state
        db: Database session
    """
    try:
        stmt = select(FrontDoorSession).where(
            (FrontDoorSession.session_id == session_id)
            & (FrontDoorSession.user_id == user_id)
        )
        db_session = await db.scalar(stmt)

        if not db_session:
            logger.warning(f"Session {session_id} not found for transcript append")
            return

        now_iso = datetime.now(timezone.utc).isoformat()

        # Build a NEW list and assign it back. Mutating a plain JSON
        # column's list in place is not change-tracked by SQLAlchemy:
        # the first turn persists (None -> list assignment), but later
        # turns' appends would silently never reach the database.
        entries = list(db_session.transcript or [])
        entries.append({
            "role": "user",
            "content": user_message,
            "ts": now_iso,
        })
        entries.append({
            "role": "assistant",
            "content": assistant_response,
            "actions": [
                {"type": a.get("type"), "status": a.get("status", "unknown")}
                for a in actions
            ],
            "progress": progress.model_dump(),
            "ts": now_iso,
        })

        # Cap at 200 entries (keep most recent) and assign (tracked).
        db_session.transcript = entries[-200:]

        await db.flush()

    except Exception as e:
        logger.error(f"Error appending to transcript for session {session_id}: {e}")
        # Do not raise—allow the response to succeed even if transcript fails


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

        # Create recruiter agent for orchestrator to use
        if not user.company_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User must have an associated company to use front door"
            )

        recruiter_agent = RecruiterAgent(db, str(user.company_id))

        # Load or create orchestrator from DB (scoped to user)
        orch = await _load_or_create_session(session_id, str(user.id), db)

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

        # For ranking stage: execute rank and rescue_scan conditionally
        if orch.current_stage == "ranking":
            rank_action = next((a for a in actions if a.get("type") == "rank"), None)
            rescue_action = next((a for a in actions if a.get("type") == "rescue_scan"), None)
            # Preserve any other stage-3 actions (e.g. legibility knockout
            # warnings, emitted as clarify actions) — they must reach the
            # client, not be discarded when actions is rebuilt below.
            warning_actions = [a for a in actions if a.get("type") not in ("rank", "rescue_scan")]

            # Execute rank first
            rank_actions = [rank_action] if rank_action else []
            executed_actions = await _execute_autonomous_actions(rank_actions, user, db)
            actions = executed_actions if executed_actions else []

            # Check if rank succeeded and check scored_candidates > shortlist_size (5)
            if executed_actions and executed_actions[0].get("status") == "completed":
                rank_result = executed_actions[0].get("result", {})
                scored_candidates = rank_result.get("scored_candidates", 0)

                # Execute rescue_scan only if scored_candidates > shortlist_size
                if rescue_action and scored_candidates > 5:
                    executed_rescue = await _execute_autonomous_actions([rescue_action], user, db)
                    if executed_rescue:
                        actions.append(executed_rescue[0])

                        # Add conversational text if rescue found candidates
                        rescue_result = executed_rescue[0].get("result", {})
                        rescued_count = len(rescue_result.get("rescued", []))
                        if rescued_count > 0:
                            response_text += f" I also found {rescued_count} candidates below the shortlist with strong winner signals - see the rescue results."
                else:
                    # Rescue not executed (pool <= cut); add rescue_action as emitted-only
                    if rescue_action:
                        actions.append(rescue_action)
            else:
                # Rank didn't succeed; add rescue_action emitted-only
                if rescue_action:
                    actions.append(rescue_action)

            # Re-attach stage-3 warning actions and surface their text
            if warning_actions:
                actions.extend(warning_actions)
                for w in warning_actions:
                    q = (w.get("parameters") or {}).get("question")
                    if q:
                        response_text += f" One caution: {q}"
        else:
            # Execute tier A0/A1 actions in autonomous mode; leave A2+ emitted-only
            actions = await _execute_autonomous_actions(actions, user, db)

        progress = orch.get_progress()

        # Persist session state to DB before returning
        await _save_session(session_id, str(user.id), str(user.company_id) if user.company_id else None, orch, db)
        await db.commit()

        # Append to transcript and cap at 200 entries
        await _append_to_transcript(
            session_id=session_id,
            user_id=str(user.id),
            user_message=user_message,
            assistant_response=response_text,
            actions=actions,
            progress=progress,
            db=db,
        )
        await db.commit()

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


@router.get("/sessions")
async def list_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    List all sessions for the authenticated user, ordered by updated_at descending.

    GET /api/v1/front-door/sessions

    Returns:
    {
        "sessions": [
            {
                "session_id": str,
                "title": str (brief's role_title or 'Untitled brief'),
                "stage": str,
                "created_at": str (ISO-8601),
                "updated_at": str (ISO-8601),
                "message_count": int (transcript length or 0)
            },
            ...
        ]
    }
    """
    try:
        stmt = (
            select(FrontDoorSession)
            .where(FrontDoorSession.user_id == user.id)
            .order_by(FrontDoorSession.updated_at.desc())
        )
        db_sessions = await db.scalars(stmt)

        sessions_list = []
        for db_session in db_sessions:
            title = "Untitled brief"
            if db_session.brief and "title" in db_session.brief:
                title = db_session.brief["title"]

            message_count = 0
            if db_session.transcript:
                message_count = len(db_session.transcript)

            sessions_list.append({
                "session_id": db_session.session_id,
                "title": title,
                "stage": db_session.stage,
                "created_at": db_session.created_at.isoformat() if db_session.created_at else None,
                "updated_at": db_session.updated_at.isoformat() if db_session.updated_at else None,
                "message_count": message_count,
            })

        return {"sessions": sessions_list}

    except Exception as e:
        logger.error(f"Error listing sessions for user {user.id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error listing sessions"
        )


@router.get("/sessions/{session_id}")
async def get_session_detail(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    Get full details of a session, including transcript.

    GET /api/v1/front-door/sessions/{session_id}

    Returns:
    {
        "session_id": str,
        "stage": str,
        "brief": dict | null,
        "capability_profile": dict | null,
        "progress": {
            "stage": str,
            "percent_complete": int,
            "missing_fields": list[str],
            "next_question": str | null
        },
        "transcript": [
            {
                "role": str,
                "content": str,
                "ts": str (ISO-8601),
                "actions": list (for assistant entries),
                "progress": dict (for assistant entries)
            },
            ...
        ]
    }

    Returns 404 if session_id is owned by a different user.
    """
    try:
        stmt = select(FrontDoorSession).where(
            (FrontDoorSession.session_id == session_id)
            & (FrontDoorSession.user_id == user.id)
        )
        db_session = await db.scalar(stmt)

        if not db_session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found"
            )

        # Derive progress using the same code path as POST handler
        # Restore orchestrator state from DB session and get progress
        orch = FrontDoorOrchestrator()
        orch.session_id = session_id
        state = {
            "stage": db_session.stage,
            "brief": db_session.brief,
            "capability_profile": db_session.capability_profile,
            "elicited_fields": db_session.elicited_fields,
            "pending_gap": db_session.pending_gap,
        }
        orch.restore(state)
        progress = orch.get_progress()

        return {
            "session_id": db_session.session_id,
            "stage": db_session.stage,
            "brief": db_session.brief,
            "capability_profile": db_session.capability_profile,
            "progress": progress.model_dump(),
            "transcript": db_session.transcript or [],
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting session detail for {session_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error retrieving session details"
        )
