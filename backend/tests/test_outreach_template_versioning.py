"""Tests for outreach template versioning and approval state machine."""
import pytest
from uuid import uuid4

from app.models.outreach_template import OutreachTemplateStatus
from app.services.outreach_template_service import OutreachTemplateService


@pytest.mark.asyncio
async def test_create_template_creates_draft_version(db, company, user):
    """Creating a template creates an initial draft version."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome to {{agency_name}}",
        body_template="Dear {{candidate_name}},\n\nWelcome!",
        created_by_id=user.id,
        db=db,
    )

    assert template.name == "Welcome Email"
    assert template.type == "email"
    assert template.version_count == 1
    assert template.active_version_id is not None

    # Reload to verify persistence
    await db.refresh(template)
    assert template.version_count == 1


@pytest.mark.asyncio
async def test_edit_draft_version_modifies_in_place(db, company, user):
    """Editing a draft version modifies it in place."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Dear {{candidate_name}},",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Edit the draft
    updated = await OutreachTemplateService.edit_draft_version(
        template_id=template.id,
        version_id=version.id,
        body_template="Updated body",
        tenant_id=company.id,
        db=db,
    )

    assert updated.id == version.id  # Same version ID
    assert updated.body_template == "Updated body"
    assert updated.version_number == 1  # Version number unchanged


@pytest.mark.asyncio
async def test_edit_non_draft_version_fails(db, company, user):
    """Editing a non-draft version fails."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Body",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve it
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )
    await OutreachTemplateService.approve_version(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        approved_by_id=user.id,
        db=db,
    )

    # Try to edit the now-approved version
    with pytest.raises(ValueError, match="Cannot edit non-draft version"):
        await OutreachTemplateService.edit_draft_version(
            template_id=template.id,
            version_id=version.id,
            body_template="New body",
            tenant_id=company.id,
            db=db,
        )


@pytest.mark.asyncio
async def test_create_new_version_increments_version_number(db, company, user):
    """Creating a new version increments version_number."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="V1 Subject",
        body_template="V1 Body",
        created_by_id=user.id,
        db=db,
    )

    # Create a second version
    v2 = await OutreachTemplateService.create_new_version(
        template_id=template.id,
        subject_template="V2 Subject",
        body_template="V2 Body",
        user_id=user.id,
        tenant_id=company.id,
        db=db,
    )

    assert v2.version_number == 2

    # Reload template to check version_count
    await db.refresh(template)
    assert template.version_count == 2


@pytest.mark.asyncio
async def test_submit_for_approval_state_transition(db, company, user):
    """Submitting a draft for approval transitions to pending_approval."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Body",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Submit for approval
    result = await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )

    assert result.status == OutreachTemplateStatus.pending_approval
    assert result.submitted_by_id == user.id
    assert result.submitted_for_approval_at is not None


@pytest.mark.asyncio
async def test_approve_version_sets_approved_status(db, company, user, approver):
    """Approving a pending_approval version transitions to approved."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Body",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Submit for approval
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )

    # Approve (by a different user)
    result = await OutreachTemplateService.approve_version(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        approved_by_id=approver.id,
        db=db,
    )

    assert result.status == OutreachTemplateStatus.approved
    assert result.approved_by_id == approver.id
    assert result.approved_at is not None


@pytest.mark.asyncio
async def test_reject_version_reverts_to_draft(db, company, user, approver):
    """Rejecting a pending_approval version reverts it to draft."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Body",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Submit for approval
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )

    # Reject
    result = await OutreachTemplateService.reject_version(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        rejected_by_id=approver.id,
        reason="Subject too generic",
        db=db,
    )

    assert result.status == OutreachTemplateStatus.draft
    assert result.rejection_reason == "Subject too generic"
    assert result.rejected_by_id == approver.id
    assert result.rejected_at is not None
    # Submission fields cleared
    assert result.submitted_for_approval_at is None
    assert result.submitted_by_id is None


@pytest.mark.asyncio
async def test_approve_version_deprecates_previous_approved(db, company, user, approver):
    """Approving a new version deprecates any previous approved version."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="V1",
        body_template="V1",
        created_by_id=user.id,
        db=db,
    )

    v1 = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve v1
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=v1.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )
    await OutreachTemplateService.approve_version(
        template_id=template.id,
        version_id=v1.id,
        tenant_id=company.id,
        approved_by_id=user.id,
        db=db,
    )

    # Create v2
    v2 = await OutreachTemplateService.create_new_version(
        template_id=template.id,
        subject_template="V2",
        body_template="V2",
        user_id=user.id,
        tenant_id=company.id,
        db=db,
    )

    # Submit and approve v2
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=v2.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )
    await OutreachTemplateService.approve_version(
        template_id=template.id,
        version_id=v2.id,
        tenant_id=company.id,
        approved_by_id=approver.id,
        db=db,
    )

    # Reload v1 to check its status
    await db.refresh(v1)
    assert v1.status == OutreachTemplateStatus.deprecated

    # v2 should be active
    await db.refresh(template)
    assert template.active_version_id == v2.id
