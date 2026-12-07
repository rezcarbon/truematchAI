"""Tests for outreach template rendering with Jinja2 and variable validation."""
import pytest

from app.models.outreach_template import OutreachTemplateStatus
from app.services.outreach_template_service import OutreachTemplateService


@pytest.mark.asyncio
async def test_render_approved_template_with_variables(db, company, user):
    """Rendering an approved template with valid variables succeeds."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome {{candidate_name}} to {{agency_name}}",
        body_template="Dear {{candidate_name}},\n\nYou have been selected for the {{role_title}} role.",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Submit and approve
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

    # Render
    result = OutreachTemplateService.render_template(
        template=version,
        variables={
            "candidate_name": "Alice Chen",
            "agency_name": "TrueMatch Inc.",
            "role_title": "Senior Engineer",
        },
    )

    assert result["subject"] == "Welcome Alice Chen to TrueMatch Inc."
    assert "Alice Chen" in result["body"]
    assert "Senior Engineer" in result["body"]


@pytest.mark.asyncio
async def test_render_draft_template_fails(db, company, user):
    """Rendering a draft template fails."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome {{candidate_name}}",
        body_template="Dear {{candidate_name}},",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Try to render draft
    with pytest.raises(ValueError, match="Cannot render unapproved template"):
        OutreachTemplateService.render_template(
            template=version,
            variables={"candidate_name": "Alice"},
        )


@pytest.mark.asyncio
async def test_render_pending_approval_template_fails(db, company, user):
    """Rendering a pending_approval template fails."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome {{candidate_name}}",
        body_template="Dear {{candidate_name}},",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Submit for approval (not yet approved)
    await OutreachTemplateService.submit_for_approval(
        template_id=template.id,
        version_id=version.id,
        tenant_id=company.id,
        submitted_by_id=user.id,
        db=db,
    )

    # Try to render
    with pytest.raises(ValueError, match="Cannot render unapproved template"):
        OutreachTemplateService.render_template(
            template=version,
            variables={"candidate_name": "Alice"},
        )


@pytest.mark.asyncio
async def test_render_deprecated_template_fails(db, company, user):
    """Rendering a deprecated template fails."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="V1",
        body_template="V1 Body",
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

    # Create v2 and approve it (which deprecates v1)
    v2 = await OutreachTemplateService.create_new_version(
        template_id=template.id,
        subject_template="V2",
        body_template="V2 Body",
        user_id=user.id,
        tenant_id=company.id,
        db=db,
    )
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
        approved_by_id=user.id,
        db=db,
    )

    # Reload v1 to get its deprecated state
    await db.refresh(v1)

    # Try to render deprecated v1
    with pytest.raises(ValueError, match="Cannot render unapproved template"):
        OutreachTemplateService.render_template(
            template=v1,
            variables={"candidate_name": "Alice"},
        )


@pytest.mark.asyncio
async def test_render_with_unknown_variable_fails(db, company, user):
    """Using a non-whitelisted variable in rendering fails."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Welcome Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Dear user: {{user_id}}",  # user_id not in whitelist
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve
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

    # Try to render with whitelisted var but template uses non-whitelisted
    # This should fail because we're passing user_id which is not whitelisted
    with pytest.raises(ValueError, match="Unknown template variable"):
        OutreachTemplateService.render_template(
            template=version,
            variables={"user_id": "123"},  # This variable is not whitelisted
        )


@pytest.mark.asyncio
async def test_render_with_all_whitelisted_variables(db, company, user):
    """Rendering with all whitelisted variables succeeds."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Comprehensive Email",
        template_type="email",
        subject_template="Hello {{candidate_name}}",
        body_template=(
            "Dear {{candidate_name}},\n\n"
            "You are applying for the {{role_title}} position at {{agency_name}}.\n"
            "Your recruiter is {{recruiter_name}}.\n\n"
            "Best regards"
        ),
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve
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

    # Render with all whitelisted variables
    result = OutreachTemplateService.render_template(
        template=version,
        variables={
            "candidate_name": "Alice Chen",
            "role_title": "Senior Engineer",
            "agency_name": "TrueMatch Inc.",
            "recruiter_name": "Bob Smith",
        },
    )

    assert "Alice Chen" in result["body"]
    assert "Senior Engineer" in result["body"]
    assert "TrueMatch Inc." in result["body"]
    assert "Bob Smith" in result["body"]


@pytest.mark.asyncio
async def test_render_with_subset_of_variables_succeeds(db, company, user):
    """Rendering with only some whitelisted variables succeeds (others unused)."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Simple Email",
        template_type="email",
        subject_template="Hello",
        body_template="Dear {{candidate_name}},\n\nBest regards",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve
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

    # Render with only candidate_name
    result = OutreachTemplateService.render_template(
        template=version,
        variables={"candidate_name": "Alice Chen"},
    )

    assert "Alice Chen" in result["body"]


@pytest.mark.asyncio
async def test_render_with_no_variables_succeeds(db, company, user):
    """Rendering a template with no variables succeeds."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="Static Email",
        template_type="email",
        subject_template="Welcome",
        body_template="Dear Candidate,\n\nWelcome!",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve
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

    # Render with no variables
    result = OutreachTemplateService.render_template(
        template=version,
        variables={},
    )

    assert result["subject"] == "Welcome"
    assert result["body"] == "Dear Candidate,\n\nWelcome!"


@pytest.mark.asyncio
async def test_render_null_subject_on_sms_template(db, company, user):
    """SMS templates with null subject_template render with None subject."""
    template = await OutreachTemplateService.create_template(
        tenant_id=company.id,
        name="SMS Alert",
        template_type="sms",
        subject_template=None,  # SMS has no subject
        body_template="Hi {{candidate_name}}, check out the {{role_title}} role!",
        created_by_id=user.id,
        db=db,
    )

    version = await OutreachTemplateService.get_version(
        version_id=template.active_version_id,
        tenant_id=company.id,
        db=db,
    )

    # Approve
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

    # Render
    result = OutreachTemplateService.render_template(
        template=version,
        variables={
            "candidate_name": "Alice",
            "role_title": "Engineer",
        },
    )

    assert result["subject"] is None
    assert "Alice" in result["body"]
    assert "Engineer" in result["body"]


@pytest.mark.asyncio
async def test_edit_creates_new_version_old_version_unchanged(db, company, user):
    """Versioning gate: editing an approved template creates a NEW draft
    version; the approved version keeps its original body and status, and
    the new draft cannot render until it is itself approved."""
    svc = OutreachTemplateService
    template = await svc.create_template(
        tenant_id=company.id, name="Intro", template_type="email",
        subject_template="Hello {{candidate_name}}",
        body_template="Original body for {{candidate_name}}",
        created_by_id=user.id, db=db,
    )
    versions = await svc.list_versions(template.id, company.id, db=db)
    v1 = versions[-1]
    await svc.submit_for_approval(template.id, v1.id, company.id, user.id, db=db)
    await svc.approve_version(template.id, v1.id, company.id, user.id, db=db)

    v2 = await svc.create_new_version(
        template.id, "Hello {{candidate_name}}",
        "Edited body for {{candidate_name}}", user.id, company.id, db=db,
    )
    assert v2.version_number == 2
    assert v2.status == OutreachTemplateStatus.draft

    v1_after = await svc.get_version(v1.id, company.id, db=db)
    assert v1_after.status == OutreachTemplateStatus.approved
    assert v1_after.body_template == "Original body for {{candidate_name}}"

    with pytest.raises(Exception):
        svc.render_template(template=v2, variables={"candidate_name": "Alice"})
    ok = svc.render_template(template=v1_after, variables={"candidate_name": "Alice"})
    assert "Original body" in ok["body"]
