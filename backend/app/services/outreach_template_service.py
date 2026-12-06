"""Service layer for outreach template operations."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import jinja2
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditTrail
from app.models.outreach_template import (
    OutreachTemplate,
    OutreachTemplateStatus,
    OutreachTemplateVersion,
)
from app.models.user import User

logger = logging.getLogger(__name__)

# Whitelist of allowed variables in templates
ALLOWED_TEMPLATE_VARIABLES = {
    "candidate_name",
    "role_title",
    "agency_name",
    "recruiter_name",
}


class OutreachTemplateService:
    """Service for managing outreach templates and versions."""

    @staticmethod
    async def create_template(
        tenant_id: UUID,
        name: str,
        template_type: str,
        subject_template: Optional[str],
        body_template: str,
        created_by_id: UUID,
        description: Optional[str] = None,
        db: AsyncSession | None = None,
    ) -> OutreachTemplate:
        """Create a new outreach template with initial draft version.

        Args:
            tenant_id: Company/tenant ID
            name: Template name
            template_type: Channel type (email, sms, whatsapp)
            subject_template: Subject line (optional, for email)
            body_template: Body template with Jinja2 variables
            created_by_id: User creating the template
            description: Optional description
            db: Database session

        Returns:
            Created OutreachTemplate with active draft version
        """
        # Create template
        template = OutreachTemplate(
            tenant_id=tenant_id,
            name=name,
            type=template_type,
            description=description,
            created_by_id=created_by_id,
        )
        db.add(template)
        await db.flush()

        # Create initial draft version
        version = OutreachTemplateVersion(
            template_id=template.id,
            tenant_id=tenant_id,
            version_number=1,
            subject_template=subject_template,
            body_template=body_template,
            status=OutreachTemplateStatus.draft,
            created_by_id=created_by_id,
        )
        db.add(version)
        await db.flush()

        # Set as active version
        template.active_version_id = version.id
        template.version_count = 1
        await db.flush()

        # Audit
        await OutreachTemplateService._audit_event(
            db,
            "outreach_template_created",
            {
                "template_id": str(template.id),
                "template_name": name,
                "version_id": str(version.id),
                "created_by": str(created_by_id),
            },
            actor_id=created_by_id,
        )

        return template

    @staticmethod
    async def edit_draft_version(
        template_id: UUID,
        version_id: UUID,
        subject_template: Optional[str] = None,
        body_template: Optional[str] = None,
        tenant_id: UUID | None = None,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion:
        """Edit a draft version in place.

        Args:
            template_id: Template ID
            version_id: Version ID (must be draft)
            subject_template: Updated subject (optional)
            body_template: Updated body (optional)
            tenant_id: Tenant ID for authorization
            db: Database session

        Returns:
            Updated version

        Raises:
            ValueError: If version not in draft state or not found
        """
        stmt = select(OutreachTemplateVersion).where(
            OutreachTemplateVersion.id == version_id
        )
        result = await db.execute(stmt)
        version = result.scalar_one_or_none()

        if not version:
            raise ValueError(f"Version not found: {version_id}")

        if version.status != OutreachTemplateStatus.draft:
            raise ValueError(f"Cannot edit non-draft version: {version_id}")

        if tenant_id and version.tenant_id != tenant_id:
            raise ValueError(f"Cross-tenant access denied: {version_id}")

        # Update in-place
        if subject_template is not None:
            version.subject_template = subject_template
        if body_template is not None:
            version.body_template = body_template
        version.updated_at = datetime.now(timezone.utc)
        await db.flush()

        return version

    @staticmethod
    async def create_new_version(
        template_id: UUID,
        subject_template: Optional[str],
        body_template: str,
        user_id: UUID,
        tenant_id: UUID,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion:
        """Create a new version by copying current active version and incrementing.

        Args:
            template_id: Template ID
            subject_template: New subject template
            body_template: New body template
            user_id: User creating the version
            tenant_id: Tenant ID
            db: Database session

        Returns:
            New version in draft state
        """
        stmt = select(OutreachTemplate).where(
            and_(
                OutreachTemplate.id == template_id,
                OutreachTemplate.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        template = result.scalar_one_or_none()

        if not template:
            raise ValueError(f"Template not found: {template_id}")

        # Create next version
        next_version_number = template.version_count + 1
        version = OutreachTemplateVersion(
            template_id=template.id,
            tenant_id=tenant_id,
            version_number=next_version_number,
            subject_template=subject_template,
            body_template=body_template,
            status=OutreachTemplateStatus.draft,
            created_by_id=user_id,
        )
        db.add(version)
        await db.flush()

        # Increment template version count
        template.version_count = next_version_number
        await db.flush()

        # Audit
        await OutreachTemplateService._audit_event(
            db,
            "outreach_template_version_created",
            {
                "template_id": str(template_id),
                "version_id": str(version.id),
                "version_number": next_version_number,
                "created_by": str(user_id),
            },
            actor_id=user_id,
        )

        return version

    @staticmethod
    async def submit_for_approval(
        template_id: UUID,
        version_id: UUID,
        tenant_id: UUID,
        submitted_by_id: UUID,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion:
        """Submit a draft version for approval.

        Args:
            template_id: Template ID
            version_id: Version ID (must be draft)
            tenant_id: Tenant ID
            submitted_by_id: User submitting
            db: Database session

        Returns:
            Updated version with status=pending_approval

        Raises:
            ValueError: If version not found or not draft
        """
        stmt = select(OutreachTemplateVersion).where(
            and_(
                OutreachTemplateVersion.id == version_id,
                OutreachTemplateVersion.template_id == template_id,
                OutreachTemplateVersion.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        version = result.scalar_one_or_none()

        if not version:
            raise ValueError(f"Version not found: {version_id}")

        if version.status != OutreachTemplateStatus.draft:
            raise ValueError(f"Cannot submit non-draft version: {version_id}")

        version.status = OutreachTemplateStatus.pending_approval
        version.submitted_for_approval_at = datetime.now(timezone.utc)
        version.submitted_by_id = submitted_by_id
        await db.flush()

        # Audit
        await OutreachTemplateService._audit_event(
            db,
            "outreach_template_version_submitted",
            {
                "template_id": str(template_id),
                "version_id": str(version_id),
                "submitted_by": str(submitted_by_id),
            },
            actor_id=submitted_by_id,
        )

        return version

    @staticmethod
    async def approve_version(
        template_id: UUID,
        version_id: UUID,
        tenant_id: UUID,
        approved_by_id: UUID,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion:
        """Approve a pending_approval version.

        Args:
            template_id: Template ID
            version_id: Version ID (must be pending_approval)
            tenant_id: Tenant ID
            approved_by_id: User approving
            db: Database session

        Returns:
            Updated version with status=approved

        Raises:
            ValueError: If version not found or not pending_approval
        """
        stmt = select(OutreachTemplateVersion).where(
            and_(
                OutreachTemplateVersion.id == version_id,
                OutreachTemplateVersion.template_id == template_id,
                OutreachTemplateVersion.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        version = result.scalar_one_or_none()

        if not version:
            raise ValueError(f"Version not found: {version_id}")

        if version.status != OutreachTemplateStatus.pending_approval:
            raise ValueError(f"Cannot approve non-pending version: {version_id}")

        # Mark any previous approved versions as deprecated
        stmt_prev = select(OutreachTemplateVersion).where(
            and_(
                OutreachTemplateVersion.template_id == template_id,
                OutreachTemplateVersion.status == OutreachTemplateStatus.approved,
                OutreachTemplateVersion.id != version_id,
            )
        )
        result_prev = await db.execute(stmt_prev)
        prev_versions = result_prev.scalars().all()
        for prev in prev_versions:
            prev.status = OutreachTemplateStatus.deprecated

        # Approve this version
        version.status = OutreachTemplateStatus.approved
        version.approved_at = datetime.now(timezone.utc)
        version.approved_by_id = approved_by_id
        await db.flush()

        # Set as active version
        stmt_tmpl = select(OutreachTemplate).where(
            OutreachTemplate.id == template_id
        )
        result_tmpl = await db.execute(stmt_tmpl)
        template = result_tmpl.scalar_one_or_none()
        if template:
            template.active_version_id = version.id
            await db.flush()

        # Audit
        await OutreachTemplateService._audit_event(
            db,
            "outreach_template_version_approved",
            {
                "template_id": str(template_id),
                "version_id": str(version_id),
                "approved_by": str(approved_by_id),
            },
            actor_id=approved_by_id,
        )

        return version

    @staticmethod
    async def reject_version(
        template_id: UUID,
        version_id: UUID,
        tenant_id: UUID,
        rejected_by_id: UUID,
        reason: str,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion:
        """Reject a pending_approval version.

        Args:
            template_id: Template ID
            version_id: Version ID (must be pending_approval)
            tenant_id: Tenant ID
            rejected_by_id: User rejecting
            reason: Rejection reason
            db: Database session

        Returns:
            Updated version (stays in pending_approval or draft?)

        Raises:
            ValueError: If version not found or not pending_approval
        """
        stmt = select(OutreachTemplateVersion).where(
            and_(
                OutreachTemplateVersion.id == version_id,
                OutreachTemplateVersion.template_id == template_id,
                OutreachTemplateVersion.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        version = result.scalar_one_or_none()

        if not version:
            raise ValueError(f"Version not found: {version_id}")

        if version.status != OutreachTemplateStatus.pending_approval:
            raise ValueError(f"Cannot reject non-pending version: {version_id}")

        # Revert to draft so user can re-edit
        version.status = OutreachTemplateStatus.draft
        version.rejection_reason = reason
        version.rejected_by_id = rejected_by_id
        version.rejected_at = datetime.now(timezone.utc)
        version.submitted_for_approval_at = None
        version.submitted_by_id = None
        await db.flush()

        # Audit
        await OutreachTemplateService._audit_event(
            db,
            "outreach_template_version_rejected",
            {
                "template_id": str(template_id),
                "version_id": str(version_id),
                "rejected_by": str(rejected_by_id),
                "reason": reason,
            },
            actor_id=rejected_by_id,
        )

        return version

    @staticmethod
    def render_template(
        template: OutreachTemplateVersion,
        variables: dict,
    ) -> dict:
        """Render a template version with provided variables.

        Args:
            template: OutreachTemplateVersion (must be approved)
            variables: Dict of variable values

        Returns:
            Dict with 'subject' and 'body' keys

        Raises:
            ValueError: If template not approved or variables invalid
        """
        if template.status != OutreachTemplateStatus.approved:
            raise ValueError(
                f"Cannot render unapproved template version: status={template.status}"
            )

        # Validate that all provided variables are in whitelist
        for var_name in variables.keys():
            if var_name not in ALLOWED_TEMPLATE_VARIABLES:
                raise ValueError(
                    f"Unknown template variable: {var_name}. "
                    f"Allowed: {', '.join(sorted(ALLOWED_TEMPLATE_VARIABLES))}"
                )

        # Create Jinja2 environment with no extensions (security)
        env = jinja2.Environment(
            autoescape=True,
            extensions=[],  # Explicitly no extensions
        )

        # Render subject
        rendered_subject = None
        if template.subject_template:
            try:
                subject_tmpl = env.from_string(template.subject_template)
                rendered_subject = subject_tmpl.render(**variables)
            except jinja2.TemplateError as e:
                raise ValueError(f"Subject template error: {e}")

        # Render body
        try:
            body_tmpl = env.from_string(template.body_template)
            rendered_body = body_tmpl.render(**variables)
        except jinja2.TemplateError as e:
            raise ValueError(f"Body template error: {e}")

        return {
            "subject": rendered_subject,
            "body": rendered_body,
        }

    @staticmethod
    async def get_template(
        template_id: UUID,
        tenant_id: UUID,
        db: AsyncSession | None = None,
    ) -> OutreachTemplate | None:
        """Get a template by ID (tenant-scoped).

        Args:
            template_id: Template ID
            tenant_id: Tenant ID (for authorization)
            db: Database session

        Returns:
            OutreachTemplate or None
        """
        stmt = select(OutreachTemplate).where(
            and_(
                OutreachTemplate.id == template_id,
                OutreachTemplate.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_version(
        version_id: UUID,
        tenant_id: UUID,
        db: AsyncSession | None = None,
    ) -> OutreachTemplateVersion | None:
        """Get a version by ID (tenant-scoped).

        Args:
            version_id: Version ID
            tenant_id: Tenant ID (for authorization)
            db: Database session

        Returns:
            OutreachTemplateVersion or None
        """
        stmt = select(OutreachTemplateVersion).where(
            and_(
                OutreachTemplateVersion.id == version_id,
                OutreachTemplateVersion.tenant_id == tenant_id,
            )
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def list_templates(
        tenant_id: UUID,
        template_type: Optional[str] = None,
        limit: int = 50,
        db: AsyncSession | None = None,
    ) -> list[OutreachTemplate]:
        """List templates for a tenant.

        Args:
            tenant_id: Tenant ID
            template_type: Filter by type (optional)
            limit: Max results
            db: Database session

        Returns:
            List of OutreachTemplate
        """
        conditions = [
            OutreachTemplate.tenant_id == tenant_id,
            OutreachTemplate.is_archived == False,
        ]
        if template_type:
            conditions.append(OutreachTemplate.type == template_type)

        stmt = select(OutreachTemplate).where(and_(*conditions)).limit(limit)
        result = await db.execute(stmt)
        return result.scalars().all()

    @staticmethod
    async def list_versions(
        template_id: UUID,
        tenant_id: UUID,
        db: AsyncSession | None = None,
    ) -> list[OutreachTemplateVersion]:
        """List all versions of a template.

        Args:
            template_id: Template ID
            tenant_id: Tenant ID (for authorization)
            db: Database session

        Returns:
            List of OutreachTemplateVersion sorted by version_number
        """
        stmt = (
            select(OutreachTemplateVersion)
            .where(
                and_(
                    OutreachTemplateVersion.template_id == template_id,
                    OutreachTemplateVersion.tenant_id == tenant_id,
                )
            )
            .order_by(OutreachTemplateVersion.version_number.desc())
        )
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
            event_type: Type of event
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
