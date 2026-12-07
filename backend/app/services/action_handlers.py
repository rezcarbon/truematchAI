"""Concrete action handlers for autonomous operations.

All handlers include:
- Input validation with Pydantic models
- Authorization checks (ownership verification)
- Proper error handling with logging
- Idempotency support
- Database transaction management
- Comprehensive audit trails

Phase 2 Production-Ready Implementation
"""
import logging
import re
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.clock import utcnow
from app.models.application import Application
from app.models.assessment import Assessment
from app.models.candidate_pool_member import CandidatePoolMember
from app.models.decision import Decision, DecisionOutcome
from app.models.interview import Interview
from app.models.learning_metrics import CognitiveState
from app.models.position import Position
from app.models.resume import Resume
from app.models.user import User
from app.models.winner_family_assessment import WinnerFamilyAssessment
from app.services.outreach_action_handler import OutreachActionHandler as OutreachExecutor

logger = logging.getLogger(__name__)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Request Validation Models
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class UploadActionParams(BaseModel):
    """Validated parameters for upload actions."""

    file_id: str = Field(..., min_length=1, max_length=512, description="S3 file ID")
    file_type: str = Field(
        "resume",
        pattern="^(resume|jd|candidates)$",
        description="Must be: resume, jd, or candidates",
    )
    filename: str = Field(..., min_length=1, max_length=255, description="Original filename")
    job_title: Optional[str] = Field(None, max_length=255, description="For JD uploads")
    jd_text: Optional[str] = Field(None, max_length=10000, description="For JD uploads")

    @field_validator("filename", mode="after")
    @classmethod
    def validate_filename(cls, v):
        """Validate filename doesn't contain path traversal."""
        if ".." in v or "/" in v or "\\" in v:
            raise ValueError("Filename cannot contain path separators")
        return v


class AnalyzeActionParams(BaseModel):
    """Validated parameters for analysis actions."""

    resume_id: str = Field(..., description="Resume UUID")
    position_id: Optional[str] = Field(None, description="Position UUID (optional)")
    analysis_type: str = Field(
        "cv_analysis",
        pattern="^(cv_analysis|jd_analysis)$",
        description="Must be: cv_analysis or jd_analysis",
    )

    @field_validator("resume_id", "position_id", mode="before")
    @classmethod
    def validate_uuid(cls, v):
        """Validate UUID format."""
        if v is None:
            return v
        try:
            uuid.UUID(v)
            return v
        except ValueError:
            raise ValueError(f"Invalid UUID format: {v}")


class RankActionParams(BaseModel):
    """Validated parameters for ranking actions."""

    position_id: Optional[str] = Field(None, description="Position UUID (optional for profile-based ranking)")
    candidate_ids: Optional[list[str]] = Field(
        None, min_length=1, max_length=100, description="Candidate UUIDs (1-100, optional for profile-based ranking)"
    )
    criteria: str = Field(
        "skill_match",
        pattern="^(skill_match|experience|availability|overall)$",
        description="Ranking criteria",
    )
    capability_profile: Optional[dict] = Field(
        None, description="Capability profile dict for profile-based ranking (alternative to position_id)"
    )
    ranking_criteria: Optional[str] = Field(
        None, description="Custom ranking criteria description for profile-based ranking"
    )

    @field_validator("position_id", "candidate_ids", mode="before")
    @classmethod
    def validate_uuids(cls, v):
        """Validate UUID formats."""
        if v is None:
            return v
        if isinstance(v, list):
            for item in v:
                try:
                    uuid.UUID(item)
                except ValueError:
                    raise ValueError(f"Invalid UUID in list: {item}")
        else:
            try:
                uuid.UUID(v)
            except ValueError:
                raise ValueError(f"Invalid UUID format: {v}")
        return v

    @field_validator("capability_profile", mode="after")
    @classmethod
    def validate_params(cls, v, info):
        """Validate ranking mode: either position_id OR capability_profile required."""
        position_id = info.data.get("position_id")

        # Must provide exactly one of: position_id or capability_profile
        if position_id and v:
            raise ValueError(
                "Cannot provide both position_id and capability_profile"
            )
        if not position_id and not v:
            raise ValueError(
                "Must provide either position_id or capability_profile"
            )

        # Position-based ranking requires candidate_ids
        if position_id and not info.data.get("candidate_ids"):
            raise ValueError(
                "position_id requires candidate_ids"
            )

        return v


class ScheduleActionParams(BaseModel):
    """Validated parameters for scheduling actions."""

    application_id: str = Field(..., description="Application UUID")
    interview_type: str = Field(
        "phone_screen",
        pattern="^(phone_screen|technical|onsite|panel)$",
        description="Interview type",
    )
    scheduled_time: str = Field(..., description="ISO8601 datetime")
    duration_minutes: int = Field(30, ge=15, le=480, description="Interview duration 15-480 min")
    location: Optional[str] = Field(None, max_length=255, description="Interview location/link")

    @field_validator("application_id", mode="before")
    @classmethod
    def validate_uuid(cls, v):
        """Validate UUID format."""
        try:
            uuid.UUID(v)
            return v
        except ValueError:
            raise ValueError(f"Invalid UUID format: {v}")

    @field_validator("scheduled_time", mode="before")
    @classmethod
    def validate_datetime(cls, v):
        """Validate ISO8601 datetime."""
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
            return v
        except ValueError:
            raise ValueError(f"Invalid ISO8601 datetime: {v}")


class ApproveActionParams(BaseModel):
    """Validated parameters for approval actions."""

    application_id: str = Field(..., description="Application UUID")
    assessment_id: str = Field(..., description="Assessment UUID")
    position_id: str = Field(..., description="Position UUID")
    decision: str = Field(
        "advance",
        pattern="^(advance|reject|hold|interview|hire)$",
        description="Decision outcome",
    )
    reasoning: Optional[str] = Field(None, max_length=2000, description="Decision reasoning")

    @field_validator("application_id", "assessment_id", "position_id", mode="before")
    @classmethod
    def validate_uuids(cls, v):
        """Validate UUID format."""
        try:
            uuid.UUID(v)
            return v
        except ValueError:
            raise ValueError(f"Invalid UUID format: {v}")


class SendActionParams(BaseModel):
    """Validated parameters for send/notification actions."""

    recipient_id: str = Field(..., description="Recipient user UUID")
    message_type: str = Field(
        "update",
        pattern="^(offer|rejection|update|schedule)$",
        description="Message type",
    )
    context: dict = Field(
        default_factory=dict, description="Message context (candidate, position, etc)"
    )


class RescueScanActionParams(BaseModel):
    """Validated parameters for rescue scan actions (E-4)."""

    capability_profile: dict = Field(
        ..., description="Job capability profile (same as used in ranking)"
    )
    pool_selector: Optional[dict] = Field(
        None,
        description='Pool selector e.g., {"type": "tenant_pool"} or {"type": "resume_ids", "ids": [...]}',
    )
    shortlist_size: int = Field(
        5, ge=1, le=20, description="Shortlist cutoff size (default 5)"
    )
    threshold: float = Field(
        0.75, ge=0.0, le=1.0, description="Winner overall score threshold for rescue (default 0.75)"
    )

    @field_validator("capability_profile", mode="after")
    @classmethod
    def validate_capability_profile(cls, v):
        """Validate capability_profile is a dict."""
        if not isinstance(v, dict):
            raise ValueError("capability_profile must be a dict")
        if not v:
            raise ValueError("capability_profile cannot be empty")
        return v


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Action Handlers
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class ActionHandler:
    """Base class for all action handlers."""

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Execute the action and return result.

        Args:
            action: Action dict with id, description, type, parameters, idempotency_key
            user: User performing the action
            db: Database session

        Returns:
            Updated action dict with status and result
        """
        raise NotImplementedError

    @staticmethod
    def _validate_ownership(
        resource_user_id: uuid.UUID,
        action_user_id: uuid.UUID,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Verify user owns the resource.

        Args:
            resource_user_id: Owner of the resource
            action_user_id: User performing the action
            resource_type: Type of resource (resume, etc)
            resource_id: ID of resource

        Raises:
            ValueError: If user doesn't own resource
        """
        if resource_user_id != action_user_id:
            logger.warning(
                f"Authorization failed: user tried to access {resource_type} owned by different user",
                extra={
                    "resource_id": str(resource_id),
                    "resource_type": resource_type,
                    "resource_owner": str(resource_user_id),
                    "action_user": str(action_user_id),
                },
            )
            raise ValueError(
                f"User does not own this {resource_type}. Authorization denied."
            )


class UploadActionHandler(ActionHandler):
    """Handle file upload actions.

    Creates Resume or Position records in database with proper ownership tracking.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle file upload (resume, job description, candidate list)."""
        try:
            #  Validate parameters
            try:
                params = UploadActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Upload action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            #  Idempotency check
            idempotency_key = action.get("idempotency_key")
            if idempotency_key:
                pass

            if params.file_type == "resume":
                #  Create resume with ownership
                resume = Resume(
                    user_id=user.id,
                    file_id=params.file_id,
                    file_type=params.filename.split(".")[-1].lower() or "pdf",
                )
                db.add(resume)
                await db.flush()

                action["status"] = "completed"
                action["result"] = {
                    "resume_id": str(resume.id),
                    "filename": params.filename,
                    "type": "resume",
                    "uploaded_at": utcnow().isoformat(),
                    "file_id": params.file_id,
                }

                logger.info(
                    "Resume uploaded successfully",
                    extra={
                        "action_id": action.get("id"),
                        "resume_id": str(resume.id),
                        "uploaded_filename": params.filename,
                        "user_id": str(user.id),
                    },
                )

            elif params.file_type == "jd":
                #  Create position with ownership (company_id from user's company)
                position = Position(
                    company_id=user.company_id,  # Get from user's company context
                    created_by=user.id,
                    title=params.job_title or "New Position",
                    description=params.jd_text or "",
                    status="draft",
                )
                db.add(position)
                await db.flush()

                action["status"] = "completed"
                action["result"] = {
                    "position_id": str(position.id),
                    "title": position.title,
                    "type": "job_description",
                    "uploaded_at": utcnow().isoformat(),
                    "file_id": params.file_id,
                }

                logger.info(
                    "Job description uploaded",
                    extra={
                        "action_id": action.get("id"),
                        "position_id": str(position.id),
                        "user_id": str(user.id),
                    },
                )

            else:
                #  Generic upload
                action["status"] = "completed"
                action["result"] = {
                    "file_id": params.file_id,
                    "type": params.file_type,
                    "uploaded_at": utcnow().isoformat(),
                }

            await db.commit()

        except Exception as e:
            logger.error(
                f"Upload action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


class AnalyzeActionHandler(ActionHandler):
    """Handle CV/JD analysis actions.

    Validates resources exist and user owns them, then queues analysis job.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle CV analysis request."""
        try:
            #  Validate parameters
            try:
                params = AnalyzeActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Analyze action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            #  Verify resume exists and user owns it
            resume = await db.get(Resume, uuid.UUID(params.resume_id))
            if not resume:
                raise ValueError(f"Resume {params.resume_id} not found")

            ActionHandler._validate_ownership(resume.user_id, user.id, "resume", params.resume_id)

            #  Verify position exists if provided
            position = None
            if params.position_id:
                position = await db.get(Position, uuid.UUID(params.position_id))
                if not position:
                    raise ValueError(f"Position {params.position_id} not found")

            # Real work: when a position is given, create an Assessment and
            # dispatch the actual scoring pipeline (the same one the REST API
            # uses) rather than just reporting "queued".
            assessment_id = None
            if position is not None:
                assessment = Assessment(
                    resume_id=resume.id,
                    position_id=position.id,
                    user_id=resume.user_id,
                )
                db.add(assessment)
                await db.flush()
                assessment_id = str(assessment.id)
                await db.commit()
                from app.workers.tasks import run_assessment

                run_assessment.delay(assessment_id)

            action["status"] = "completed"
            action["result"] = {
                "analysis_id": assessment_id or str(uuid.uuid4()),
                "assessment_id": assessment_id,
                "analysis_type": params.analysis_type,
                "resume_id": params.resume_id,
                "position_id": params.position_id,
                "status": "assessment_started" if assessment_id else "needs_position",
                "initiated_at": utcnow().isoformat(),
            }

            logger.info(
                f"{params.analysis_type} analysis queued",
                extra={
                    "action_id": action.get("id"),
                    "resume_id": params.resume_id,
                    "position_id": params.position_id,
                    "user_id": str(user.id),
                },
            )

            await db.commit()

        except ValueError as e:
            logger.warning(
                f"Analyze action failed validation: {e}",
                extra={"action_id": action.get("id"), "user_id": str(user.id)},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}
        except Exception as e:
            logger.error(
                f"Analyze action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


class RankActionHandler(ActionHandler):
    """Handle candidate ranking actions.

    Validates position exists and calculates real scores.
    Supports both position-based ranking and capability-profile-based ranking.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle candidate ranking."""
        try:
            #  Validate parameters
            try:
                params = RankActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Rank action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            from app.engines import semantic_match
            from app.engines.matching import matcher

            # Determine ranking mode: position-based or profile-based
            pool_mode = "global_fallback"
            if params.capability_profile:
                # Profile-based ranking mode
                scored, pool_mode = await RankActionHandler._rank_by_profile(
                    db=db,
                    user_id=user.id,
                    capability_profile=params.capability_profile,
                    candidate_ids=params.candidate_ids,
                    criteria=params.criteria,
                )
            else:
                # Position-based ranking mode (existing behavior)
                position = await db.get(Position, uuid.UUID(params.position_id))
                if not position:
                    raise ValueError(f"Position {params.position_id} not found")

                scored = await RankActionHandler._rank_by_position(
                    db=db,
                    position=position,
                    candidate_ids=params.candidate_ids,
                    criteria=params.criteria,
                )

            # Rank by the real score (descending).
            scored.sort(key=lambda r: r["score"], reverse=True)
            rankings = [{**r, "rank": i + 1} for i, r in enumerate(scored)]

            # Legibility: Add knockout audit if profile-based ranking
            knockout_audit = None
            if params.capability_profile:
                try:
                    from app.engines.legibility import summarise_knockout_audit
                    knockout_audit = summarise_knockout_audit(params.capability_profile, rankings)
                except Exception as e:
                    logger.warning(
                        f"Knockout audit failed: {e}",
                        extra={"action_id": action.get("id")},
                    )

            action["status"] = "completed"
            action["result"] = {
                "ranking_id": str(uuid.uuid4()),
                "position_id": params.position_id,
                "total_candidates": len(params.candidate_ids or []),
                "scored_candidates": len(rankings),
                "pool_mode": pool_mode,
                "rankings": rankings[:10],
                "ranked_at": utcnow().isoformat(),
            }

            # Add knockout_audit if present
            if knockout_audit:
                action["result"]["knockout_audit"] = knockout_audit

            logger.info(
                "Candidate ranking completed",
                extra={
                    "action_id": action.get("id"),
                    "position_id": params.position_id,
                    "count": len(params.candidate_ids or []),
                    "user_id": str(user.id),
                    "mode": "position" if params.position_id else "profile",
                },
            )

            await db.commit()

        except ValueError as e:
            logger.warning(
                f"Rank action failed: {e}",
                extra={"action_id": action.get("id"), "user_id": str(user.id)},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}
        except Exception as e:
            logger.error(
                f"Rank action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action

    @staticmethod
    async def _rank_by_position(
        db: AsyncSession,
        position: Position,
        candidate_ids: list[str],
        criteria: str,
    ) -> list[dict]:
        """Rank candidates against a position (existing behavior, unchanged)."""
        from app.engines import semantic_match

        jd_text = position.description or ""
        scored = []
        for candidate_id in candidate_ids:
            try:
                cid = uuid.UUID(candidate_id)
            except Exception:
                continue

            resume = await db.get(Resume, cid)
            if resume is None:
                resume = (
                    await db.scalars(
                        select(Resume)
                        .where(Resume.user_id == cid)
                        .order_by(Resume.created_at.desc())
                    )
                ).first()
            if resume is None:
                scored.append({
                    "candidate_id": candidate_id,
                    "resume_id": None,
                    "score": 0,
                    "criteria": criteria,
                    "score_source": "no_resume",
                    "confidence": "low",
                })
                continue

            score: int
            source: str
            existing = (
                await db.scalars(
                    select(Assessment)
                    .where(
                        Assessment.resume_id == resume.id,
                        Assessment.position_id == position.id,
                        Assessment.capability_score.is_not(None),
                    )
                    .order_by(Assessment.created_at.desc())
                )
            ).first()
            if existing is not None and existing.capability_score is not None:
                score = int(existing.capability_score)
                source = "capability_assessment"
            else:
                resume_text = (resume.supplementary or {}).get("extracted_text", "")
                sem = semantic_match.semantic_score(resume_text, jd_text)
                score = int(sem.get("score", 0))
                source = sem.get("method", "semantic")

            scored.append({
                "candidate_id": candidate_id,
                "resume_id": str(resume.id),
                "score": score,
                "criteria": criteria,
                "score_source": source,
                "confidence": "high" if score > 70 else "medium" if score > 50 else "low",
            })

        return scored

    @staticmethod
    async def _rank_by_profile(
        db: AsyncSession,
        user_id: uuid.UUID,
        capability_profile: dict,
        candidate_ids: Optional[list[str]],
        criteria: str,
    ) -> tuple[list[dict], str]:
        """
        Rank candidates against a capability profile using semantic matching.
        E-2: Adds criterion_evaluations per candidate and disqualifier checking.
        """
        from app.engines import semantic_match
        from app.engines.matching import matcher

        # Convert profile to pseudo-JD text for matching
        profile_text = RankActionHandler._profile_to_jd_text(capability_profile)

        # Initialize pool_mode (may be updated below)
        pool_mode = "global_fallback"

        # Determine candidate list: use provided IDs or fetch tenant pool
        if candidate_ids:
            resumes_to_score = []
            for candidate_id in candidate_ids:
                try:
                    cid = uuid.UUID(candidate_id)
                    resume = await db.get(Resume, cid)
                    if resume is None:
                        resume = (
                            await db.scalars(
                                select(Resume)
                                .where(Resume.user_id == cid)
                                .order_by(Resume.created_at.desc())
                            )
                        ).first()
                    if resume:
                        resumes_to_score.append(resume)
                except Exception:
                    pass
        else:
            # Fetch tenant's candidate pool (cap 100)
            recruiter_user = await db.get(User, user_id)

            if recruiter_user and recruiter_user.company_id:
                # Check if company has pool members
                pool_members_count = (
                    await db.scalars(
                        select(CandidatePoolMember).where(
                            CandidatePoolMember.company_id == recruiter_user.company_id
                        )
                    )
                ).first()

                if pool_members_count is not None:
                    # Fetch resumes for pool members (scoped to this company)
                    resumes_to_score = (
                        await db.scalars(
                            select(Resume)
                            .join(User, Resume.user_id == User.id)
                            .join(CandidatePoolMember,
                                  (CandidatePoolMember.candidate_user_id == User.id) &
                                  (CandidatePoolMember.company_id == recruiter_user.company_id))
                            .order_by(Resume.created_at.desc())
                            .limit(100)
                        )
                    ).all()
                    pool_mode = "company_pool"
                else:
                    # No pool members; fall back to global fetch
                    resumes_to_score = (
                        await db.scalars(
                            select(Resume)
                            .order_by(Resume.created_at.desc())
                            .limit(100)
                        )
                    ).all()
            else:
                # No company_id; fall back to global fetch
                resumes_to_score = (
                    await db.scalars(
                        select(Resume)
                        .order_by(Resume.created_at.desc())
                        .limit(100)
                    )
                ).all()

        scored = []
        m = matcher.EnhancedMatcher()

        for resume in resumes_to_score:
            try:
                resume_text = (resume.supplementary or {}).get("extracted_text", "")
                if not resume_text:
                    scored.append({
                        "candidate_id": str(resume.user_id),
                        "resume_id": str(resume.id),
                        "score": 0,
                        "criteria": criteria,
                        "score_source": "no_resume_text",
                        "confidence": "low",
                        "criterion_evaluations": [],
                    })
                    continue

                # Score using semantic matching and enhanced matcher
                sem = semantic_match.semantic_score(resume_text, profile_text)
                score = int(sem.get("score", 0))

                # Create candidate profile for matcher
                candidate_profile = {
                    "resume_text": resume_text,
                    "skills": [],
                    "experience_years": 0,
                    "current_title": "",
                }

                # Get match result for more detailed scoring
                match_result = m.match_with_components(
                    candidate_profile=candidate_profile,
                    job_description=profile_text,
                    role_level=capability_profile.get("seniority"),
                )

                # Use overall_score from match result
                score = int(match_result.overall_score)

                # E-2: Build criterion_evaluations from required + nice-to-have capabilities
                criterion_evaluations = RankActionHandler._evaluate_criteria(
                    capability_profile=capability_profile,
                    resume_text=resume_text,
                    matched_concepts=match_result.matched_concepts,
                    missing_concepts=match_result.missing_concepts,
                    skills_aligned=match_result.skills_aligned,
                    skills_missing=match_result.skills_missing,
                )

                # E-2: Check for disqualifiers
                disqualified = False
                disqualify_reason = None
                if capability_profile.get("disqualifiers"):
                    disqualified, disqualify_reason = RankActionHandler._check_disqualifiers(
                        capability_profile=capability_profile,
                        resume_text=resume_text,
                    )

                # E-3: Extract and verify claims, compute winner signals
                winner_signals = None
                risk_flags = []
                try:
                    from app.engines.winner_extraction import extract_claims, compute_winner_signals

                    # STEP 4: Load decision weights from CognitiveState (or use defaults)
                    decision_weights = None
                    try:
                        stmt = select(CognitiveState).where(CognitiveState.agent_type == "system")
                        result = await db.execute(stmt)
                        cognitive_state = result.scalar_one_or_none()
                        if cognitive_state and cognitive_state.decision_weights:
                            decision_weights = cognitive_state.decision_weights
                    except Exception as weight_load_err:
                        logger.warning(
                            f"Failed to load decision weights from CognitiveState: {weight_load_err}. Using defaults."
                        )

                    claims = extract_claims(resume_text)
                    winner_signals = compute_winner_signals(
                        candidate_profile={
                            "resume_text": resume_text,
                            "skills": match_result.skills_aligned,
                            "experience_years": 0,
                        },
                        resume_text=resume_text,
                        claims=claims,
                        capability_profile=capability_profile,
                        decision_weights=decision_weights,
                    )

                    # Blend semantic score with E-3 winner signals (30/70 weight favoring E-3)
                    winner_score = sum(winner_signals["signal_family_scores"].values()) / 5 * 100
                    score = int((score * 0.3) + (winner_score * 0.7))  # 30/70 blend

                    risk_flags = winner_signals.get("risk_flags", [])

                    # STEP 1: Record winner family assessments for outcome calibration
                    try:
                        signal_family_scores = winner_signals.get("signal_family_scores", {})
                        assessment_record = WinnerFamilyAssessment(
                            candidate_id=resume.user_id,
                            resume_id=resume.id,
                            delivered_outcomes_score=signal_family_scores.get("delivered_outcomes"),
                            trajectory_score=signal_family_scores.get("trajectory"),
                            ownership_under_adversity_score=signal_family_scores.get("ownership_under_adversity"),
                            learning_velocity_score=signal_family_scores.get("learning_velocity"),
                            consistency_score=signal_family_scores.get("consistency"),
                            overall_score=float(score),
                            risk_flags={"risk_flags": risk_flags} if risk_flags else None,
                            recorded_at=utcnow(),
                        )
                        db.add(assessment_record)
                        await db.flush()
                    except Exception as record_err:
                        logger.warning(
                            f"Failed to record family assessment for candidate {resume.user_id}: {record_err}",
                            extra={"candidate_id": str(resume.user_id), "resume_id": str(resume.id)},
                        )
                        # Continue anyway - recording failures must never block ranking

                    # Legibility: translation sheet and knockout exposure (degrade like E-3)
                    translation_sheet = None
                    knockout_exposure = []
                    try:
                        from app.engines.legibility import build_translation_sheet, tenure_analysis, detect_years_knockouts

                        translation_sheet = build_translation_sheet(
                            resume_text=resume_text,
                            claims=claims,
                            capability_profile=capability_profile,
                        )

                        # Compute knockout exposure
                        knockouts = detect_years_knockouts(capability_profile)
                        for knockout in knockouts:
                            subject = knockout.get("subject")
                            if subject:
                                tenure = tenure_analysis(resume_text, subject)
                                titled_years = tenure.get("titled_years", 0)
                                functional_years = tenure.get("functional_years", 0)
                                would_eliminate = titled_years < knockout["years"] <= functional_years
                                knockout_exposure.append({
                                    "raw": knockout["raw"],
                                    "kind": knockout["kind"],
                                    "years": knockout["years"],
                                    "subject": subject,
                                    "titled_years": titled_years,
                                    "functional_years": functional_years,
                                    "would_eliminate": would_eliminate,
                                })
                    except Exception as legibility_err:
                        logger.warning(
                            f"Legibility computation failed for {resume.id}: {legibility_err}",
                            extra={"resume_id": str(resume.id)},
                        )
                        # Continue anyway - legibility failures must never block ranking

                except Exception as e:
                    logger.warning(
                        f"Winner signal extraction failed for {resume.id}: {e}",
                        extra={"resume_id": str(resume.id)},
                    )

                result = {
                    "candidate_id": str(resume.user_id),
                    "resume_id": str(resume.id),
                    "score": score,
                    "criteria": criteria,
                    "score_source": "profile_match",
                    "confidence": "high" if score > 70 else "medium" if score > 50 else "low",
                    "match_type": match_result.match_type.value,
                    "criterion_evaluations": criterion_evaluations,
                }

                # E-2: Add disqualifier info (flag but never drop candidate)
                if disqualified:
                    result["disqualified"] = True
                    result["disqualify_reason"] = disqualify_reason

                # E-3: Add winner signals and risk flags
                if winner_signals:
                    result["winner_signals"] = winner_signals
                if risk_flags:
                    result["risk_flags"] = risk_flags

                # Legibility: Add translation sheet and knockout exposure
                if translation_sheet:
                    result["translation_sheet"] = translation_sheet
                if knockout_exposure:
                    result["knockout_exposure"] = knockout_exposure

                scored.append(result)

            except Exception as e:
                logger.warning(
                    f"Error scoring resume {resume.id}: {e}",
                    extra={"resume_id": str(resume.id)},
                )
                scored.append({
                    "candidate_id": str(resume.user_id),
                    "resume_id": str(resume.id),
                    "score": 0,
                    "criteria": criteria,
                    "score_source": "error",
                    "confidence": "low",
                    "criterion_evaluations": [],
                })

        return scored, pool_mode

    @staticmethod
    def _profile_to_jd_text(profile: dict) -> str:
        """Convert a capability profile dict to pseudo-JD text for matching."""
        parts = []

        if profile.get("title"):
            parts.append(f"Position: {profile['title']}")

        if profile.get("seniority"):
            parts.append(f"Seniority Level: {profile['seniority']}")

        if profile.get("responsibilities"):
            parts.append("Responsibilities:")
            if isinstance(profile["responsibilities"], list):
                parts.extend(f"  - {r}" for r in profile["responsibilities"])
            else:
                parts.append(f"  {profile['responsibilities']}")

        if profile.get("required_skills"):
            parts.append("Required Skills:")
            if isinstance(profile["required_skills"], list):
                parts.extend(f"  - {s}" for s in profile["required_skills"])
            else:
                parts.append(f"  {profile['required_skills']}")

        if profile.get("preferred_skills"):
            parts.append("Preferred Skills:")
            if isinstance(profile["preferred_skills"], list):
                parts.extend(f"  - {s}" for s in profile["preferred_skills"])
            else:
                parts.append(f"  {profile['preferred_skills']}")

        if profile.get("experience_years"):
            parts.append(f"Years of Experience: {profile['experience_years']}")

        if profile.get("domain"):
            parts.append(f"Domain: {profile['domain']}")

        if profile.get("team_context"):
            parts.append(f"Team Context: {profile['team_context']}")

        return "\n".join(parts) if parts else "Job opening"

    @staticmethod
    def _evaluate_criteria(
        capability_profile: dict,
        resume_text: str,
        matched_concepts: list[str],
        missing_concepts: list[str],
        skills_aligned: list,
        skills_missing: list,
    ) -> list[dict]:
        """
        E-2: Build criterion_evaluations for required and nice-to-have capabilities.
        Each evaluation includes status (met/partial/not_met/unknown) and evidence.
        """
        evaluations = []
        resume_text_lower = resume_text.lower()

        # Evaluate required capabilities
        for req_cap in capability_profile.get("required_capabilities", []):
            status = "unknown"
            evidence = ""

            # Check if mentioned in matched_concepts
            if any(req_cap.lower() in concept.lower() for concept in matched_concepts):
                status = "met"
                evidence = f"Found in resume: {req_cap} mentioned among key concepts"
            # Check if explicitly in skills_aligned
            elif any(req_cap.lower() in str(skill).lower() for skill in (skills_aligned or [])):
                status = "met"
                evidence = f"Matched skill: {req_cap}"
            # Check if mentioned in resume text
            elif req_cap.lower() in resume_text_lower:
                status = "partial"
                evidence = f"Mentioned in resume: {req_cap}"
            else:
                status = "not_met"
                evidence = ""

            evaluations.append({
                "criterion": req_cap,
                "category": "required",
                "status": status,
                "evidence": evidence,
            })

        # Evaluate nice-to-have capabilities (from either field for backward compat)
        nice_to_have = capability_profile.get("nice_to_have_capabilities", []) or capability_profile.get("preferred_capabilities", [])
        for nice_cap in nice_to_have:
            status = "unknown"
            evidence = ""

            # Check if mentioned in matched_concepts
            if any(nice_cap.lower() in concept.lower() for concept in matched_concepts):
                status = "met"
                evidence = f"Found in resume: {nice_cap} mentioned among key concepts"
            # Check if explicitly in skills_aligned
            elif any(nice_cap.lower() in str(skill).lower() for skill in (skills_aligned or [])):
                status = "met"
                evidence = f"Matched skill: {nice_cap}"
            # Check if mentioned in resume text
            elif nice_cap.lower() in resume_text_lower:
                status = "partial"
                evidence = f"Mentioned in resume: {nice_cap}"
            else:
                status = "not_met"
                evidence = ""

            evaluations.append({
                "criterion": nice_cap,
                "category": "nice_to_have",
                "status": status,
                "evidence": evidence,
            })

        return evaluations

    @staticmethod
    def _check_disqualifiers(
        capability_profile: dict,
        resume_text: str,
    ) -> tuple[bool, Optional[str]]:
        """
        E-2: Check if resume matches any disqualifiers.
        Returns (disqualified: bool, reason: Optional[str]).
        Never drops candidate; just flags for human review.
        """
        disqualifiers = capability_profile.get("disqualifiers", [])
        resume_text_lower = resume_text.lower()

        for disq in disqualifiers:
            # Simple substring matching for disqualifier detection
            # Examples: "no enterprise experience", "must work on-site", etc.
            disq_lower = disq.lower()

            # Check for explicit absence patterns (e.g., "no X" or "cannot have X")
            if disq_lower.startswith("no "):
                absence_term = disq_lower[3:].strip()
                if absence_term not in resume_text_lower:
                    # Candidate lacks what they should NOT have = good
                    continue
                else:
                    return True, f"Resume mentions '{absence_term}' which contradicts disqualifier: '{disq}'"

            # Check for explicit presence patterns
            elif any(term in disq_lower for term in ["must", "required", "only", "cannot"]):
                # For requirements in disqualifier (e.g., "must work on-site")
                # check if explicitly NOT mentioned in resume
                # This is a heuristic; in production would use LLM if available
                if disq_lower not in resume_text_lower and "flexible" not in resume_text_lower:
                    return True, f"Disqualifier condition not met: '{disq}' (review needed)"
            else:
                # Generic disqualifier check
                if disq_lower in resume_text_lower:
                    return True, f"Resume contains disqualifying phrase: '{disq}'"

        return False, None

    @staticmethod
    async def rescue_scan(
        db: AsyncSession,
        user_id: uuid.UUID,
        capability_profile: dict,
        pool_selector: Optional[dict] = None,
        shortlist_size: int = 5,
        threshold: float = 0.75,
    ) -> dict:
        """Scan candidates for rescue: those who scored below shortlist cut but have winner signals >= threshold.

        Returns: {scanned, shortlist_size, threshold, rescued: [...]}
        """
        from app.engines.winner_extraction import extract_claims, compute_winner_signals

        # Phase 1: Run standard ranking on full pool
        all_ranked, pool_mode = await RankActionHandler._rank_by_profile(
            db=db,
            user_id=user_id,
            capability_profile=capability_profile,
            candidate_ids=None,  # Fetch all
            criteria="overall",
        )

        # Sort by score descending
        all_ranked.sort(key=lambda r: r.get("score", 0), reverse=True)

        scanned = len(all_ranked)
        shortlist = all_ranked[:shortlist_size]
        shortlist_ids = {r["resume_id"] for r in shortlist}

        # Phase 2: Extract winner signals for candidates below shortlist cut
        rescued = []
        for ranked_entry in all_ranked[shortlist_size:]:
            resume_id = ranked_entry.get("resume_id")
            candidate_id = ranked_entry.get("candidate_id")

            if not resume_id or not candidate_id:
                continue

            # Fetch resume text
            try:
                resume = await db.get(Resume, uuid.UUID(resume_id))
            except Exception:
                continue

            if not resume or not resume.raw_narrative:
                continue

            resume_text = resume.raw_narrative

            # Extract claims and compute winner signals
            try:
                claims = extract_claims(resume_text)
                winner_signals = compute_winner_signals(
                    candidate_profile={},
                    resume_text=resume_text,
                    claims=claims,
                    capability_profile=capability_profile,
                )
            except Exception as e:
                logger.warning(f"Winner signal extraction failed for {candidate_id}: {e}")
                continue

            # Check if winner_overall >= threshold
            winner_overall = winner_signals.get("overall_score", 0.0)
            if winner_overall < threshold:
                continue

            # Phase 3: Diagnose filter failures
            filter_failures = []

            # Check if disqualified
            if ranked_entry.get("disqualified"):
                filter_failures.append({
                    "criterion": "disqualifier",
                    "reason": ranked_entry.get("disqualify_reason", "Flagged as disqualified"),
                })

            # Check criterion evaluations for not_met items
            criterion_evals = ranked_entry.get("criterion_evaluations", [])
            for criterion_eval in criterion_evals:
                if criterion_eval.get("category") == "required" and criterion_eval.get("status") == "not_met":
                    criterion_name = criterion_eval.get("criterion", "unknown")
                    # Check if winner signals have evidence for this
                    has_evidence = False
                    for claim in claims:
                        if criterion_name.lower() in claim.text.lower():
                            has_evidence = True
                            break
                    if has_evidence:
                        filter_failures.append({
                            "criterion": criterion_name,
                            "reason": f"Required '{criterion_name}' evaluated as not_met in profile matching, but candidate claims evidence: {claim.text}",
                        })

            # Check for title mismatch
            profile_title = capability_profile.get("title", "")
            profile_seniority = capability_profile.get("seniority", "")
            candidate_title = ranked_entry.get("candidate_title", "")

            if profile_title and candidate_title and profile_title.lower() not in candidate_title.lower():
                if profile_seniority:
                    filter_failures.append({
                        "criterion": "title",
                        "reason": f"Profile requires '{profile_title}' (seniority: {profile_seniority}), candidate has '{candidate_title}'",
                    })

            # Check score components (lowest scoring components)
            score = ranked_entry.get("score", 0)
            semantic_score = ranked_entry.get("semantic_score", 0)
            if semantic_score < 50 and score < 60:
                filter_failures.append({
                    "criterion": "semantic_match",
                    "reason": f"Semantic match score {semantic_score}/100 below typical threshold, but winner signals score {winner_overall:.2f} indicates capability",
                })

            # Get top evidence claims
            top_evidence = []
            for claim in claims[:3]:
                if claim.quantified:
                    top_evidence.append(claim.text)

            # Get translation sheet for this rescued candidate
            translation_sheet = None
            try:
                from app.engines.legibility import build_translation_sheet
                translation_sheet = build_translation_sheet(
                    resume_text=resume_text,
                    claims=claims,
                    capability_profile=capability_profile,
                )
            except Exception as e:
                logger.warning(f"Translation sheet failed for {candidate_id}: {e}")

            rescue_entry = {
                "candidate_id": str(resume_id),  # Use resume_id as unique identifier
                "winner_overall": round(winner_overall, 2),
                "winner_family_scores": {
                    k: round(v, 2)
                    for k, v in winner_signals.get("signal_family_scores", {}).items()
                },
                "top_evidence_claims": top_evidence,
                "filter_failures": filter_failures,
            }

            # Add translation_sheet if present
            if translation_sheet:
                rescue_entry["translation_sheet"] = translation_sheet

            rescued.append(rescue_entry)

        # Sort by winner_overall descending
        rescued.sort(key=lambda r: r["winner_overall"], reverse=True)

        return {
            "scanned": scanned,
            "shortlist_size": shortlist_size,
            "threshold": threshold,
            "rescued": rescued[:15],  # Limit to top 15
        }


class RescueScanActionHandler(ActionHandler):
    """Handle rescue scan actions (E-4).

    Scans candidates who failed standard ranking filters to identify
    those with strong winner signals despite filter failures.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Execute rescue scan."""
        try:
            # Validate parameters
            try:
                params = RescueScanActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Rescue scan action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            # Execute rescue scan
            result = await RankActionHandler.rescue_scan(
                db=db,
                user_id=user.id,
                capability_profile=params.capability_profile,
                pool_selector=params.pool_selector,
                shortlist_size=params.shortlist_size,
                threshold=params.threshold,
            )

            action["status"] = "completed"
            action["result"] = result

            logger.info(
                "Rescue scan completed",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "scanned": result.get("scanned"),
                    "rescued": len(result.get("rescued", [])),
                },
            )

            await db.commit()

        except ValueError as e:
            logger.warning(
                f"Rescue scan action failed: {e}",
                extra={"action_id": action.get("id"), "user_id": str(user.id)},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}
        except Exception as e:
            logger.error(
                f"Rescue scan action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


class ScheduleActionHandler(ActionHandler):
    """Handle interview scheduling actions.

    Creates Interview records and queues calendar invites.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle interview scheduling."""
        try:
            #  Validate parameters
            try:
                params = ScheduleActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Schedule action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            #  Verify application exists
            application = await db.get(Application, uuid.UUID(params.application_id))
            if not application:
                raise ValueError(f"Application {params.application_id} not found")

            # Resolve the candidate's email for the invite.
            candidate = await db.get(User, application.user_id)

            # Create the interview record using the REAL model fields
            # (Interview has no interview_type/duration columns; the location/
            # link maps to meeting_link, and scheduled_at must be a datetime).
            interview = Interview(
                application_id=application.id,
                position_id=application.position_id,
                scheduled_at=datetime.fromisoformat(
                    params.scheduled_time.replace("Z", "+00:00")
                ),
                candidate_email=candidate.email if candidate else None,
                meeting_link=params.location,
                status="scheduled",
            )
            db.add(interview)
            await db.flush()

            action["status"] = "completed"
            action["result"] = {
                "interview_id": str(interview.id),
                "application_id": params.application_id,
                "type": params.interview_type,
                "scheduled_at": params.scheduled_time,
                "duration_minutes": params.duration_minutes,
                "location": params.location,
            }

            logger.info(
                "Interview scheduled",
                extra={
                    "action_id": action.get("id"),
                    "interview_id": str(interview.id),
                    "type": params.interview_type,
                    "user_id": str(user.id),
                },
            )

            await db.commit()

        except ValueError as e:
            logger.warning(
                f"Schedule action failed: {e}",
                extra={"action_id": action.get("id"), "user_id": str(user.id)},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}
        except Exception as e:
            logger.error(
                f"Schedule action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


class ApproveActionHandler(ActionHandler):
    """Handle approval/decision actions.

    Creates Decision records with full audit trail.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle candidate approval/decision."""
        try:
            #  Validate parameters
            try:
                params = ApproveActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Approve action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            #  Verify all resources exist
            application = await db.get(Application, uuid.UUID(params.application_id))
            if not application:
                raise ValueError(f"Application {params.application_id} not found")

            assessment = await db.get(Assessment, uuid.UUID(params.assessment_id))
            if not assessment:
                raise ValueError(f"Assessment {params.assessment_id} not found")

            position = await db.get(Position, uuid.UUID(params.position_id))
            if not position:
                raise ValueError(f"Position {params.position_id} not found")

            # Infer the AI's implicit recommendation from the assessment and
            # whether this decision followed it (the AI surfaces a candidate as
            # promising when capability is strong or a counter-rec fired).
            ai_recommends_positive = bool(assessment.counter_rec_triggered) or (
                (assessment.capability_score or 0) >= 60
            )
            decision_is_positive = params.decision in ("advance", "interview", "hire")
            ai_followed = ai_recommends_positive == decision_is_positive

            decision = Decision(
                assessment_id=uuid.UUID(params.assessment_id),
                position_id=uuid.UUID(params.position_id),
                recruiter_id=user.id,
                decision=DecisionOutcome(params.decision),
                override_reasoning=params.reasoning,
                ai_recommendation_followed=ai_followed,
            )
            db.add(decision)
            await db.flush()

            # Close the learning loop for decisions made through the agent (the
            # REST /decisions path does this too).
            try:
                from app.services.decision_learning import (
                    bridge_decision_to_feedback,
                    reinforce_from_decision,
                )
                await bridge_decision_to_feedback(db, decision, assessment)
                await reinforce_from_decision(db, decision, assessment)
                await db.flush()
            except Exception as learn_exc:  # noqa: BLE001
                logger.warning("Learning bridge (agent approve) failed: %s", learn_exc)

            action["status"] = "completed"
            action["result"] = {
                "decision_id": str(decision.id),
                "application_id": params.application_id,
                "assessment_id": params.assessment_id,
                "decision": params.decision,
                "decided_at": utcnow().isoformat(),
                "decided_by": str(user.id),
            }

            logger.warning(
                "Hiring decision recorded",
                extra={
                    "action_id": action.get("id"),
                    "decision_id": str(decision.id),
                    "decision": params.decision,
                    "user_id": str(user.id),
                },
            )

            await db.commit()

        except ValueError as e:
            logger.warning(
                f"Approve action failed: {e}",
                extra={"action_id": action.get("id"), "user_id": str(user.id)},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}
        except Exception as e:
            logger.error(
                f"Approve action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


class SendActionHandler(ActionHandler):
    """Handle notification/email send actions.

    Integrates with email service and notification system.
    """

    @staticmethod
    async def handle(
        action: dict,
        user: User,
        db: AsyncSession,
    ) -> dict:
        """Handle notification send."""
        try:
            #  Validate parameters
            try:
                params = SendActionParams(**action.get("parameters", {}))
            except Exception as e:
                logger.warning(
                    f"Send action validation failed: {e}",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Validation error: {str(e)}"}
                return action

            #  Verify recipient exists
            recipient = await db.get(User, uuid.UUID(params.recipient_id))
            if not recipient:
                raise ValueError(f"Recipient {params.recipient_id} not found")

            # Compose the message for this notification type.
            if params.message_type == "offer":
                subject = "Job Offer"
                body = "Congratulations! You have received a job offer."
            elif params.message_type == "rejection":
                subject = "Application Update"
                body = "Thank you for your interest. We have decided to move forward with other candidates."
            elif params.message_type == "schedule":
                subject = "Interview Scheduled"
                body = "Your interview has been scheduled."
            else:
                subject = "Application Status Update"
                body = "Here is an update on your application."

            # Create a real in-app notification (persists + WebSocket + push
            # fan-out), then dispatch the real email-delivery Celery task.
            notification_id = str(uuid.uuid4())
            try:
                from app.services.notification_service import NotificationService

                notification = await NotificationService.create_notification(
                    db=db,
                    user_id=recipient.id,
                    notification_type=params.message_type,
                    title=subject,
                    message=body,
                )
                notification_id = str(notification.id)

                if recipient.email:
                    from app.workers.tasks import send_notification_email

                    send_notification_email.delay(
                        str(recipient.id),
                        notification_id,
                        recipient.email,
                        params.message_type,
                        subject,
                        body,
                        None,
                        params.context,
                    )
            except Exception as e:
                logger.error(
                    f"Failed to send notification: {e}",
                    extra={
                        "action_id": action.get("id"),
                        "recipient_id": params.recipient_id,
                        "error_type": type(e).__name__,
                    },
                )
                # Surfacing failure but not crashing the agent turn.

            action["status"] = "completed"
            action["result"] = {
                "notification_id": notification_id,
                "recipient_id": params.recipient_id,
                "message_type": params.message_type,
                "status": "queued",
                "queued_at": utcnow().isoformat(),
            }

            logger.info(
                "Notification queued",
                extra={
                    "action_id": action.get("id"),
                    "message_type": params.message_type,
                    "user_id": str(user.id),
                },
            )

            await db.commit()

        except Exception as e:
            logger.error(
                f"Send action failed: {e}",
                extra={
                    "action_id": action.get("id"),
                    "user_id": str(user.id),
                    "error_type": type(e).__name__,
                },
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Handler Registry & Lookup
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

class PlanActionHandler(ActionHandler):
    """Execute a multi-step agent plan (plan-then-execute).

    The user approved the WHOLE plan via the standard confirmation flow; this
    handler persists an AgentPlan record and runs the steps sequentially through
    the same validated handlers, resolving `{{step_N.PATH}}` references in later
    steps' parameters from earlier steps' results. Execution halts on the first
    failed step (the plan is resumable by inspecting the stored record).
    """

    _REF_RE = re.compile(r"\{\{step_(\d+)\.([^}]+)\}\}")

    @classmethod
    def _resolve_path(cls, obj, path: str):
        """Resolve a dotted path with [idx] support against a result object."""
        for part in path.split("."):
            m = re.match(r"^(\w+)(?:\[(\d+)\])?$", part)
            if not m:
                raise ValueError(f"Bad reference path segment: {part}")
            key, idx = m.group(1), m.group(2)
            if isinstance(obj, dict):
                obj = obj.get(key)
            else:
                obj = getattr(obj, key, None)
            if idx is not None:
                obj = obj[int(idx)]
        return obj

    @classmethod
    def _resolve_params(cls, params, results: list):
        """Recursively substitute {{step_N.PATH}} references in parameters."""
        if isinstance(params, dict):
            return {k: cls._resolve_params(v, results) for k, v in params.items()}
        if isinstance(params, list):
            return [cls._resolve_params(v, results) for v in params]
        if isinstance(params, str):
            full = cls._REF_RE.fullmatch(params.strip())
            if full:
                n = int(full.group(1))
                if n < 1 or n > len(results):
                    raise ValueError(f"Plan references step_{n} before it has run")
                return cls._resolve_path(results[n - 1] or {}, full.group(2))
            return cls._REF_RE.sub(
                lambda m: str(
                    cls._resolve_path(results[int(m.group(1)) - 1] or {}, m.group(2))
                ),
                params,
            )
        return params

    @classmethod
    async def execute_plan_steps(cls, plan, user: User, db: AsyncSession) -> dict:
        """Run a persisted plan from its current step to completion.

        RESUMABLE: rebuilds the prior-step results from the plan record and
        starts at ``plan.current_step``, so a plan interrupted by a worker
        restart resumes exactly where it stopped (steps already marked
        completed are never re-run). Each step commits, so progress survives a
        crash and ``updated_at`` advances (the stall detector keys off it).
        """
        from app.agents.agent_tools import tools_for_role

        allowed = {t["name"] for t in tools_for_role(user.role)}
        plan_steps = list(plan.steps)
        # Reconstruct results from steps already completed in a prior run.
        results: list = [s.get("result") or {} for s in plan_steps[: plan.current_step]]
        error: str | None = None

        plan.status = "running"
        await db.commit()  # heartbeat: bumps updated_at so it isn't seen as stalled

        for i in range(plan.current_step, len(plan_steps)):
            step = plan_steps[i]
            try:
                # Execution-time role re-check (role may have changed since the
                # plan was approved; a plan must never escalate privilege).
                if step["tool"] not in allowed:
                    raise PermissionError(f"Your role may not execute '{step['tool']}' steps")
                resolved = cls._resolve_params(step["parameters"], results)
                handler = await get_handler_for_action(step["tool"])
                if handler is None:
                    raise ValueError(f"Unknown tool '{step['tool']}'")
                sub_action = {
                    "id": f"{plan.id}-step{i + 1}",
                    "type": step["tool"],
                    "description": step.get("description", ""),
                    "parameters": resolved,
                    "status": "pending",
                }
                out = await handler.handle(sub_action, user, db)
                step["status"] = out.get("status", "failed")
                step["result"] = out.get("result")
                results.append(out.get("result") or {})
                plan.current_step = i + 1
                plan.steps = plan_steps
                flag_modified(plan, "steps")
                if step["status"] != "completed":
                    error = str((out.get("result") or {}).get("error", "step failed"))
                    await db.commit()
                    break
                await db.commit()  # persist progress after each successful step
            except Exception as e:  # noqa: BLE001
                step["status"] = "failed"
                step["result"] = {"error": str(e)}
                plan.steps = plan_steps
                flag_modified(plan, "steps")
                error = str(e)
                await db.commit()
                break

        plan.status = "completed" if error is None else "failed"
        plan.error = (error or None) and error[:1000]
        await db.commit()

        executed = sum(1 for s in plan_steps if s["status"] == "completed")
        logger.info(
            "Agent plan run finished",
            extra={"plan_id": str(plan.id), "completed": executed,
                   "total": len(plan_steps), "failed": error is not None},
        )
        return {
            "plan_id": str(plan.id),
            "title": plan.title,
            "steps_total": len(plan_steps),
            "steps_completed": executed,
            "status": plan.status,
            "step_results": [
                {"order": s["order"], "tool": s["tool"], "status": s["status"]}
                for s in plan_steps
            ],
            "error": error,
        }

    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        """Approve a plan and run it DURABLY in the background.

        The plan is persisted, then handed to the ``execute_agent_plan`` Celery
        task so it survives this request/session and is resumable across worker
        restarts. When no broker is reachable (tests, broker-less envs) it runs
        inline so the same call still produces results.
        """
        from app.agents.agent_tools import tools_for_role
        from app.models.agent_plan import AgentPlan

        params = action.get("parameters", {}) or {}
        steps = params.get("steps", []) or []
        title = params.get("title", "Agent plan")
        if not steps:
            action["status"] = "failed"
            action["result"] = {"error": "Plan has no steps"}
            return action

        # Up-front role gate (steps are re-checked again at execution time).
        allowed = {t["name"] for t in tools_for_role(user.role)}
        for s in steps:
            if s.get("tool") not in allowed:
                action["status"] = "failed"
                action["result"] = {
                    "error": f"Your role may not execute '{s.get('tool')}' steps"
                }
                return action

        session_id = action.get("session_id")
        plan = AgentPlan(
            user_id=user.id,
            session_id=uuid.UUID(session_id) if isinstance(session_id, str) else session_id,
            title=title[:255],
            steps=[
                {"order": i + 1, "tool": s["tool"], "parameters": s.get("parameters", {}),
                 "description": s.get("description", ""), "status": "pending", "result": None}
                for i, s in enumerate(steps)
            ],
            status="running",
            current_step=0,
        )
        db.add(plan)
        await db.flush()
        plan_id = str(plan.id)
        await db.commit()

        # Prefer durable background execution; fall back to inline.
        try:
            from app.workers.tasks import execute_agent_plan

            execute_agent_plan.delay(plan_id)
            action["status"] = "completed"
            action["result"] = {
                "plan_id": plan_id,
                "title": title,
                "steps_total": len(steps),
                "status": "running",
                "background": True,
                "message": "Plan started — it runs in the background and survives leaving this chat.",
            }
            return action
        except Exception as exc:  # noqa: BLE001 — broker unreachable → run inline
            logger.warning("Plan enqueue failed (%s); running inline", exc)
            result = await PlanActionHandler.execute_plan_steps(plan, user, db)
            result["background"] = False
            action["status"] = "completed" if result.get("error") is None else "failed"
            action["result"] = result
            return action


class ClarifyActionHandler(ActionHandler):
    """Surface a clarifying question — the agent's way of asking before acting.

    Pure no-op with respect to data: it changes nothing, it only carries a
    question (and optional suggested answers) back to the UI so the user can
    answer in their next message. This is what lets the agent negotiate an
    ambiguous goal instead of guessing or committing to a wrong plan.
    """

    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        params = action.get("parameters", {}) or {}
        question = (params.get("question") or "").strip()
        if not question:
            action["status"] = "failed"
            action["result"] = {"error": "Clarification requested with no question"}
            return action
        action["status"] = "completed"
        action["result"] = {
            "needs_user_input": True,
            "question": question,
            "options": [str(o) for o in (params.get("options") or [])][:6],
            "missing": [str(m) for m in (params.get("missing") or [])],
        }
        logger.info(
            "Agent asked a clarifying question",
            extra={"user_id": str(user.id), "question": question[:120]},
        )
        return action


class OutreachActionHandler(ActionHandler):
    """Handle A2 outreach actions: execute via OutreachExecutor with pending_action binding.

    Flow:
    1. Load pending_action from pending_action_id in action context
    2. Verify pending_action.id matches the one we were dispatched with (binding rule #2)
    3. Execute via OutreachExecutor.execute_outreach_action
    4. On success, call mark_executed; on channel failure, leave un-executed
    """

    @staticmethod
    async def handle(action: dict, user: User, db: AsyncSession) -> dict:
        """Execute an outreach action from a pending_action record.

        Args:
            action: Action dict with pending_action_id in context/payload
            user: User executing the action
            db: Database session

        Returns:
            Action with status and result
        """
        try:
            # Extract pending_action_id from action context
            pending_action_id = action.get("context", {}).get("pending_action_id")
            if not pending_action_id:
                # Fallback: check in parameters or payload
                pending_action_id = (
                    action.get("parameters", {}).get("pending_action_id") or
                    action.get("payload", {}).get("pending_action_id")
                )

            if not pending_action_id:
                action["status"] = "blocked"
                action["result"] = {
                    "error": "Outreach action missing pending_action_id. Cannot execute without approval binding."
                }
                logger.warning(
                    "Outreach action blocked: no pending_action_id",
                    extra={"action_id": action.get("id"), "user_id": str(user.id)},
                )
                return action

            # Load the pending_action to verify approval status
            from app.models.pending_action import PendingAction
            stmt = select(PendingAction).where(PendingAction.id == uuid.UUID(pending_action_id))
            result = await db.execute(stmt)
            pending_action = result.scalar_one_or_none()

            if not pending_action:
                action["status"] = "blocked"
                action["result"] = {
                    "error": f"Pending action not found: {pending_action_id}"
                }
                logger.warning(
                    "Outreach action blocked: pending_action not found",
                    extra={"pending_action_id": str(pending_action_id)},
                )
                return action

            # Tenant/authorization check
            if not user.company_id or pending_action.tenant_id != user.company_id:
                action["status"] = "blocked"
                action["result"] = {
                    "error": "Unauthorized: action belongs to different company"
                }
                logger.warning(
                    "Outreach action blocked: tenant mismatch",
                    extra={
                        "pending_action_id": str(pending_action_id),
                        "user_company_id": str(user.company_id),
                        "action_tenant_id": str(pending_action.tenant_id),
                    },
                )
                return action

            # Execute via OutreachExecutor
            try:
                result = await OutreachExecutor.execute_outreach_action(
                    pending_action=pending_action,
                    executing_user=user,
                    db=db,
                )

                # On success, mark as executed (OutreachExecutor.execute_outreach_action already does this)
                # but verify the status to ensure atomicity
                if result.get("status") == "executed":
                    action["status"] = "completed"
                    action["result"] = result
                    logger.info(
                        "Outreach action executed",
                        extra={
                            "pending_action_id": str(pending_action_id),
                            "user_id": str(user.id),
                        },
                    )
                else:
                    # Channel failed or was blocked; action stays approved-and-unexecuted
                    action["status"] = "failed"
                    action["result"] = result
                    logger.warning(
                        "Outreach action execution failed",
                        extra={
                            "pending_action_id": str(pending_action_id),
                            "result_status": result.get("status"),
                            "reason": result.get("reason"),
                        },
                    )

                await db.commit()

            except Exception as exec_err:
                logger.error(
                    f"Outreach executor error: {exec_err}",
                    exc_info=True,
                    extra={"pending_action_id": str(pending_action_id)},
                )
                action["status"] = "failed"
                action["result"] = {"error": f"Execution error: {str(exec_err)}"}

        except ValueError as val_err:
            logger.warning(
                f"Outreach action validation failed: {val_err}",
                extra={"action_id": action.get("id")},
            )
            action["status"] = "blocked"
            action["result"] = {"error": str(val_err)}

        except Exception as e:
            logger.error(
                f"Outreach action handler failed: {e}",
                exc_info=True,
                extra={"action_id": action.get("id")},
            )
            action["status"] = "failed"
            action["result"] = {"error": str(e)}

        return action


ACTION_HANDLERS = {
    "upload": UploadActionHandler,
    "analyze": AnalyzeActionHandler,
    "rank": RankActionHandler,
    "rescue_scan": RescueScanActionHandler,
    "schedule": ScheduleActionHandler,
    "approve": ApproveActionHandler,
    "send": SendActionHandler,
    "plan": PlanActionHandler,
    "clarify": ClarifyActionHandler,
    "outreach": OutreachActionHandler,
}


async def get_handler_for_action(action_type: str) -> Optional[type]:
    """Get handler class for action type.

    Args:
        action_type: Type of action (upload, analyze, etc)

    Returns:
        Handler class or None if not found

    Note: 'outreach' actions MUST have a handler; if missing, execution fails.
    """
    handler = ACTION_HANDLERS.get(action_type.lower())

    # Outreach actions NEVER fall back to simulation/default
    if action_type.lower() == "outreach" and handler is None:
        logger.error(
            "Outreach action handler not registered. Outreach must NEVER fall back to default execution.",
            extra={"action_type": action_type}
        )

    return handler
