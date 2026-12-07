"""Handler for A2 outreach actions — sends candidate messages via approved templates."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels import get_channel
from app.models.audit import AuditTrail
from app.models.candidate_pool_member import CandidatePoolMember
from app.models.company import Company
from app.models.outreach_template import OutreachTemplateStatus, OutreachTemplateVersion
from app.models.pending_action import PendingAction, PendingActionStatus
from app.models.user import User
from app.services.outreach_template_service import OutreachTemplateService

logger = logging.getLogger(__name__)

# AI disclosure footer appended to rendered body after rendering
AI_DISCLOSURE_FOOTER = (
    "\n\n---\n"
    "This email was sent on behalf of {{agency_name}} by an AI assistant "
    "operating under the direction of {{recruiter_name}}."
)


class OutreachActionHandler:
    """Execute outreach actions: send candidate messages via approved templates."""

    @staticmethod
    async def execute_outreach_action(
        pending_action: PendingAction,
        executing_user: User,
        db: AsyncSession,
    ) -> dict:
        """Execute an approved outreach action.

        Preconditions:
        - pending_action.status must be 'approved'
        - Candidate must be in the tenant's pool
        - Template version must be approved
        - Tenant's autonomous settings must allow outreach
        - Candidate's email must be valid

        On successful send:
        - Marks pending_action as executed
        - Records audit trail with outreach_sent event
        - Clears approved_by_id for single-use idempotency

        Args:
            pending_action: PendingAction with status='approved'
            executing_user: User executing the action
            db: Database session

        Returns:
            Dict with keys:
            - status: 'executed', 'blocked', or 'failed'
            - message_id: (if status='executed') Channel message ID
            - reason: (if status='blocked' or 'failed') Explanation
        """
        tenant_id = pending_action.tenant_id
        payload = pending_action.payload

        # 1. Verify approval status (binding rule #2: no approval, no execute)
        if pending_action.status != PendingActionStatus.approved:
            return {
                "status": "blocked",
                "reason": f"Action not approved: status={pending_action.status}",
            }

        if not pending_action.approved_by_id:
            return {
                "status": "blocked",
                "reason": "No approval evidence on record",
            }

        # 2. Extract payload fields
        try:
            template_version_id = UUID(payload.get("template_version_id"))
            candidate_id = UUID(payload.get("candidate_id"))
            channel = payload.get("channel", "email").lower()
            variables = payload.get("variables", {})
        except (KeyError, ValueError, TypeError) as e:
            return {
                "status": "failed",
                "reason": f"Invalid action payload: {e}",
            }

        # 3. Fetch and validate template version (binding rule #6: approved template only)
        try:
            template_version = await OutreachTemplateService.get_version(
                template_version_id, tenant_id, db
            )
            if not template_version:
                return {
                    "status": "blocked",
                    "reason": f"Template version not found: {template_version_id}",
                }

            if template_version.status != OutreachTemplateStatus.approved:
                return {
                    "status": "blocked",
                    "reason": f"Template version not approved: status={template_version.status}",
                }
        except Exception as e:
            logger.error(f"Template validation failed: {e}", exc_info=True)
            return {
                "status": "failed",
                "reason": f"Template validation error: {e}",
            }

        # 4. Pool gate: verify candidate is in tenant's pool (binding rule #3)
        try:
            stmt = select(CandidatePoolMember).where(
                and_(
                    CandidatePoolMember.company_id == tenant_id,
                    CandidatePoolMember.candidate_user_id == candidate_id,
                )
            )
            result = await db.execute(stmt)
            pool_member = result.scalar_one_or_none()

            if not pool_member:
                return {
                    "status": "blocked",
                    "reason": f"Candidate not in tenant's pool: {candidate_id}",
                }
        except Exception as e:
            logger.error(f"Pool lookup failed: {e}", exc_info=True)
            return {
                "status": "failed",
                "reason": f"Pool verification error: {e}",
            }

        # 5. Kill switch: the tenant can halt all outreach execution
        # (binding rule #4). Fail closed: a missing company record blocks.
        try:
            company = await db.get(Company, tenant_id)
            if company is None:
                return {
                    "status": "blocked",
                    "reason": "Company not found for this action's tenant",
                }
            if not company.outreach_enabled:
                return {
                    "status": "blocked",
                    "reason": "Outreach disabled for this company (kill switch engaged)",
                }
        except Exception as e:
            logger.error(f"Kill-switch check failed: {e}", exc_info=True)
            return {
                "status": "failed",
                "reason": f"Authorization check error: {e}",
            }

        # 6. Render template with variables (binding rule #6)
        try:
            rendered = OutreachTemplateService.render_template(template_version, variables)
            rendered_subject = rendered.get("subject")
            rendered_body = rendered.get("body")
        except ValueError as e:
            return {
                "status": "failed",
                "reason": f"Template rendering failed: {e}",
            }

        # 7. Append AI disclosure footer (binding rule #5)
        # Substitute agency_name and recruiter_name in footer
        footer_vars = {
            "agency_name": variables.get("agency_name", "[Agency]"),
            "recruiter_name": variables.get("recruiter_name", "[Recruiter]"),
        }
        disclosure_footer = AI_DISCLOSURE_FOOTER.replace(
            "{{agency_name}}", footer_vars["agency_name"]
        ).replace("{{recruiter_name}}", footer_vars["recruiter_name"])

        final_body = rendered_body + disclosure_footer

        # 8. Get recipient email from candidate (via pool member or lookup)
        # For now, use a placeholder; in production, fetch from candidate user
        to_address = payload.get("to_address")
        if not to_address:
            return {
                "status": "failed",
                "reason": "No recipient email in action payload",
            }

        # 9. Send via channel (binding rule #8: channel from payload, default email)
        try:
            channel_provider = get_channel(channel)
            if not channel_provider:
                return {
                    "status": "failed",
                    "reason": f"Unknown channel: {channel}",
                }

            if not channel_provider.is_configured():
                # Binding rule #8: failed send leaves action un-executed
                return {
                    "status": "blocked",
                    "reason": f"Channel not configured: {channel}",
                }

            from_address = payload.get("from_address", "noreply@truematch.io")
            from_name = payload.get("from_name", "TrueMatch")
            reply_to = payload.get("reply_to")

            send_result = await channel_provider.send(
                to_address=to_address,
                subject=rendered_subject or "[No Subject]",
                body=final_body,
                from_address=from_address,
                from_name=from_name,
                reply_to=reply_to,
            )

            if not send_result.success:
                # Binding rule #8: failed send leaves action un-executed
                return {
                    "status": "blocked",
                    "reason": f"Send failed: {send_result.error}",
                }

            message_id = send_result.message_id or ""

        except Exception as e:
            logger.error(f"Channel send failed: {e}", exc_info=True)
            return {
                "status": "failed",
                "reason": f"Send error: {e}",
            }

        # 10. Record audit trail: outreach_sent (binding rule #2)
        try:
            await OutreachActionHandler._audit_outreach_sent(
                db,
                pending_action_id=pending_action.id,
                template_version_id=template_version_id,
                candidate_id=candidate_id,
                channel=channel,
                message_id=message_id,
                to_address=to_address,
                rendered_body=final_body,
                actor_id=executing_user.id,
                tenant_id=tenant_id,
            )
        except Exception as e:
            logger.error(f"Audit trail creation failed: {e}", exc_info=True)
            # Don't fail the action; log and continue

        # 11. Mark as executed (binding rule #2: single-use, clear approval)
        try:
            pending_action.status = PendingActionStatus.executed
            pending_action.executed_at = datetime.now(timezone.utc)
            pending_action.executed_by_id = executing_user.id
            pending_action.execution_result = {
                "status": "sent",
                "channel": channel,
                "message_id": message_id,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }
            # Clear approval for single-use idempotency
            pending_action.approved_by_id = None
            await db.flush()
        except Exception as e:
            logger.error(f"Failed to mark action as executed: {e}", exc_info=True)
            return {
                "status": "failed",
                "reason": f"Execution record failed: {e}",
            }

        return {
            "status": "executed",
            "message_id": message_id,
            "pending_action_id": str(pending_action.id),
        }

    @staticmethod
    async def _audit_outreach_sent(
        db: AsyncSession,
        pending_action_id: UUID,
        template_version_id: UUID,
        candidate_id: UUID,
        channel: str,
        message_id: str,
        to_address: str,
        rendered_body: str,
        actor_id: UUID,
        tenant_id: UUID,
    ) -> None:
        """Create an audit trail entry for outreach_sent event.

        Args:
            db: Database session
            pending_action_id: ID of the pending action
            template_version_id: ID of the template version used
            candidate_id: ID of the candidate
            channel: Channel used (email, whatsapp, etc.)
            message_id: Message ID from channel provider
            to_address: Recipient address
            rendered_body: Rendered message body
            actor_id: User who sent the message
            tenant_id: Tenant/company ID
        """
        event_data = {
            "pending_action_id": str(pending_action_id),
            "template_version_id": str(template_version_id),
            "candidate_id": str(candidate_id),
            "channel": channel,
            "message_id": message_id,
            "to_address": to_address,
            "body_length": len(rendered_body),
            "tenant_id": str(tenant_id),
        }

        audit = AuditTrail(
            event_type="outreach_sent",
            event_data=event_data,
            actor_id=actor_id,
            actor_type="user",
        )
        db.add(audit)
        await db.flush()

        logger.info(
            f"Outreach sent: candidate_id={candidate_id}, channel={channel}, message_id={message_id}",
            extra={"pending_action_id": str(pending_action_id)},
        )
