"""API endpoints for outreach templates and versioning."""
from typing import Generic, Optional, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_current_user, get_db
from app.models.user import User
from app.models.outreach_template import OutreachTemplate, OutreachTemplateVersion
from app.services.outreach_template_service import OutreachTemplateService
from pydantic import BaseModel, Field

T = TypeVar("T")


class ListResponse(BaseModel, Generic[T]):
    """Generic list wrapper for collection endpoints."""

    items: list[T]
    total: Optional[int] = None


router = APIRouter(prefix="/outreach/templates", tags=["outreach_templates"])


# ============================================================================
# Schemas
# ============================================================================

class CreateTemplateRequest(BaseModel):
    """Request to create a new outreach template."""
    name: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., description="Template channel type: email, sms, whatsapp")
    subject_template: Optional[str] = Field(None, description="Subject for email")
    body_template: str = Field(..., min_length=1)
    description: Optional[str] = None


class UpdateTemplateVersionRequest(BaseModel):
    """Request to update a draft template version."""
    subject_template: Optional[str] = None
    body_template: Optional[str] = None


class SubmitForApprovalRequest(BaseModel):
    """Request to submit a version for approval."""
    version_id: UUID


class ApproveVersionRequest(BaseModel):
    """Request to approve a version."""
    version_id: UUID


class RejectVersionRequest(BaseModel):
    """Request to reject a version."""
    version_id: UUID
    reason: str = Field(..., min_length=1)


class RenderTemplateRequest(BaseModel):
    """Request to render a template version."""
    version_id: UUID
    variables: dict = Field(default_factory=dict)


class TemplateVersionSchema(BaseModel):
    """Outreach template version."""
    id: UUID
    template_id: UUID
    version_number: int
    subject_template: Optional[str]
    body_template: str
    status: str
    created_at: str
    created_by_id: Optional[UUID]
    submitted_for_approval_at: Optional[str]
    approved_at: Optional[str]
    rejected_at: Optional[str]
    rejection_reason: Optional[str]


class TemplateSchema(BaseModel):
    """Outreach template."""
    id: UUID
    name: str
    type: str
    description: Optional[str]
    version_count: int
    active_version_id: Optional[UUID]
    created_at: str
    created_by_id: Optional[UUID]
    is_archived: bool


class RenderResult(BaseModel):
    """Rendered template result."""
    subject: Optional[str]
    body: str


# ============================================================================
# Endpoints
# ============================================================================

@router.post(
    "",
    response_model=TemplateSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create new outreach template",
)
async def create_template(
    req: CreateTemplateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TemplateSchema:
    """Create a new outreach template (draft version)."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.create_template(
        tenant_id=user.company_id,
        name=req.name,
        template_type=req.type,
        subject_template=req.subject_template,
        body_template=req.body_template,
        created_by_id=user.id,
        description=req.description,
        db=db,
    )
    await db.commit()

    return TemplateSchema(
        id=template.id,
        name=template.name,
        type=template.type,
        description=template.description,
        version_count=template.version_count,
        active_version_id=template.active_version_id,
        created_at=template.created_at.isoformat(),
        created_by_id=template.created_by_id,
        is_archived=template.is_archived,
    )


@router.get(
    "",
    response_model=ListResponse[TemplateSchema],
    summary="List outreach templates",
)
async def list_templates(
    template_type: Optional[str] = None,
    limit: int = 50,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[TemplateSchema]:
    """List templates for current tenant."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    templates = await OutreachTemplateService.list_templates(
        tenant_id=user.company_id,
        template_type=template_type,
        limit=limit,
        db=db,
    )

    return ListResponse(
        items=[
            TemplateSchema(
                id=t.id,
                name=t.name,
                type=t.type,
                description=t.description,
                version_count=t.version_count,
                active_version_id=t.active_version_id,
                created_at=t.created_at.isoformat(),
                created_by_id=t.created_by_id,
                is_archived=t.is_archived,
            )
            for t in templates
        ]
    )


@router.put(
    "/{template_id}/versions/{version_id}",
    response_model=TemplateVersionSchema,
    summary="Edit draft template version",
)
async def edit_template_version(
    template_id: UUID,
    version_id: UUID,
    req: UpdateTemplateVersionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TemplateVersionSchema:
    """Edit a draft version in-place."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    # Verify template exists and belongs to tenant
    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        version = await OutreachTemplateService.edit_draft_version(
            template_id=template_id,
            version_id=version_id,
            subject_template=req.subject_template,
            body_template=req.body_template,
            tenant_id=user.company_id,
            db=db,
        )
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return TemplateVersionSchema(
        id=version.id,
        template_id=version.template_id,
        version_number=version.version_number,
        subject_template=version.subject_template,
        body_template=version.body_template,
        status=version.status.value,
        created_at=version.created_at.isoformat(),
        created_by_id=version.created_by_id,
        submitted_for_approval_at=version.submitted_for_approval_at.isoformat() if version.submitted_for_approval_at else None,
        approved_at=version.approved_at.isoformat() if version.approved_at else None,
        rejected_at=version.rejected_at.isoformat() if version.rejected_at else None,
        rejection_reason=version.rejection_reason,
    )


@router.post(
    "/{template_id}/submit-approval",
    response_model=TemplateVersionSchema,
    summary="Submit template version for approval",
)
async def submit_for_approval(
    template_id: UUID,
    req: SubmitForApprovalRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TemplateVersionSchema:
    """Submit a draft version for approval."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        version = await OutreachTemplateService.submit_for_approval(
            template_id=template_id,
            version_id=req.version_id,
            tenant_id=user.company_id,
            submitted_by_id=user.id,
            db=db,
        )
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return TemplateVersionSchema(
        id=version.id,
        template_id=version.template_id,
        version_number=version.version_number,
        subject_template=version.subject_template,
        body_template=version.body_template,
        status=version.status.value,
        created_at=version.created_at.isoformat(),
        created_by_id=version.created_by_id,
        submitted_for_approval_at=version.submitted_for_approval_at.isoformat() if version.submitted_for_approval_at else None,
        approved_at=version.approved_at.isoformat() if version.approved_at else None,
        rejected_at=version.rejected_at.isoformat() if version.rejected_at else None,
        rejection_reason=version.rejection_reason,
    )


@router.post(
    "/{template_id}/approve",
    response_model=TemplateVersionSchema,
    summary="Approve a template version",
)
async def approve_version(
    template_id: UUID,
    req: ApproveVersionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TemplateVersionSchema:
    """Approve a pending_approval version."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        version = await OutreachTemplateService.approve_version(
            template_id=template_id,
            version_id=req.version_id,
            tenant_id=user.company_id,
            approved_by_id=user.id,
            db=db,
        )
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return TemplateVersionSchema(
        id=version.id,
        template_id=version.template_id,
        version_number=version.version_number,
        subject_template=version.subject_template,
        body_template=version.body_template,
        status=version.status.value,
        created_at=version.created_at.isoformat(),
        created_by_id=version.created_by_id,
        submitted_for_approval_at=version.submitted_for_approval_at.isoformat() if version.submitted_for_approval_at else None,
        approved_at=version.approved_at.isoformat() if version.approved_at else None,
        rejected_at=version.rejected_at.isoformat() if version.rejected_at else None,
        rejection_reason=version.rejection_reason,
    )


@router.post(
    "/{template_id}/reject",
    response_model=TemplateVersionSchema,
    summary="Reject a template version",
)
async def reject_version(
    template_id: UUID,
    req: RejectVersionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TemplateVersionSchema:
    """Reject a pending_approval version."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        version = await OutreachTemplateService.reject_version(
            template_id=template_id,
            version_id=req.version_id,
            tenant_id=user.company_id,
            rejected_by_id=user.id,
            reason=req.reason,
            db=db,
        )
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return TemplateVersionSchema(
        id=version.id,
        template_id=version.template_id,
        version_number=version.version_number,
        subject_template=version.subject_template,
        body_template=version.body_template,
        status=version.status.value,
        created_at=version.created_at.isoformat(),
        created_by_id=version.created_by_id,
        submitted_for_approval_at=version.submitted_for_approval_at.isoformat() if version.submitted_for_approval_at else None,
        approved_at=version.approved_at.isoformat() if version.approved_at else None,
        rejected_at=version.rejected_at.isoformat() if version.rejected_at else None,
        rejection_reason=version.rejection_reason,
    )


@router.get(
    "/{template_id}/versions",
    response_model=ListResponse[TemplateVersionSchema],
    summary="List all versions of a template",
)
async def list_versions(
    template_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[TemplateVersionSchema]:
    """List all versions of a template."""
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    versions = await OutreachTemplateService.list_versions(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )

    return ListResponse(
        items=[
            TemplateVersionSchema(
                id=v.id,
                template_id=v.template_id,
                version_number=v.version_number,
                subject_template=v.subject_template,
                body_template=v.body_template,
                status=v.status.value,
                created_at=v.created_at.isoformat(),
                created_by_id=v.created_by_id,
                submitted_for_approval_at=v.submitted_for_approval_at.isoformat() if v.submitted_for_approval_at else None,
                approved_at=v.approved_at.isoformat() if v.approved_at else None,
                rejected_at=v.rejected_at.isoformat() if v.rejected_at else None,
                rejection_reason=v.rejection_reason,
            )
            for v in versions
        ]
    )


@router.post(
    "/{template_id}/versions/{version_id}/render",
    response_model=RenderResult,
    summary="Render template version with variables",
)
async def render_template(
    template_id: UUID,
    version_id: UUID,
    req: RenderTemplateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RenderResult:
    """Render a template version with provided variables.

    Only approved versions can be rendered. Variables are whitelisted:
    candidate_name, role_title, agency_name, recruiter_name.
    """
    if not user.company_id:
        raise HTTPException(status_code=403, detail="User not associated with a company")

    template = await OutreachTemplateService.get_template(
        template_id=template_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    version = await OutreachTemplateService.get_version(
        version_id=version_id,
        tenant_id=user.company_id,
        db=db,
    )
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")

    if version.template_id != template_id:
        raise HTTPException(status_code=400, detail="Version does not belong to template")

    try:
        result = OutreachTemplateService.render_template(
            template=version,
            variables=req.variables,
        )
        return RenderResult(
            subject=result["subject"],
            body=result["body"],
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
