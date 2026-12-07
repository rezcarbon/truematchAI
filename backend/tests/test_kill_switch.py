"""Kill-switch tests: tenant outreach kill switch (binding rule #4).

Covers:
1. Company.outreach_enabled defaults to True.
2. The outreach-switch endpoint flips the flag and /me reflects it.
3. With the switch engaged, executing an approved outreach action is
   blocked BEFORE any channel send, and the action stays approved.
"""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.action_executor import ActionExecutor
from app.api.v1.companies import get_current_company, set_outreach_switch
from app.channels import SendResult
from app.models.candidate_pool_member import CandidatePoolMember
from app.models.company import Company
from app.models.outreach_template import (
    OutreachTemplate,
    OutreachTemplateStatus,
    OutreachTemplateVersion,
)
from app.models.pending_action import PendingAction, PendingActionStatus
from app.models.user import User, UserRole
from app.schemas.companies import OutreachSwitchUpdate
from app.services.pending_action_service import PendingActionService


async def _setup_approved_action(db: AsyncSession, user: User, company):
    """Build the full approved-outreach stack, mirroring the wiring tests."""
    template = OutreachTemplate(
        id=uuid4(),
        tenant_id=company.id,
        name="KS Template",
        type="email",
        created_by_id=user.id,
    )
    db.add(template)
    await db.flush()

    template_version = OutreachTemplateVersion(
        id=uuid4(),
        template_id=template.id,
        tenant_id=company.id,
        version_number=1,
        subject_template="Hi {{candidate_name}}",
        body_template="Hi {{candidate_name}}, this is a test.",
        status=OutreachTemplateStatus.approved,
        approved_by_id=user.id,
    )
    db.add(template_version)
    await db.flush()

    candidate_id = uuid4()
    candidate = User(
        id=candidate_id,
        email="ks-candidate@example.com",
        role=UserRole.candidate,
    )
    db.add(candidate)
    await db.flush()

    db.add(
        CandidatePoolMember(
            id=uuid4(),
            company_id=company.id,
            candidate_user_id=candidate_id,
            source="test",
        )
    )
    await db.flush()

    pending_action = await PendingActionService.create_pending_action(
        tenant_id=company.id,
        action_type="outreach",
        tier="A2",
        payload={
            "template_version_id": str(template_version.id),
            "candidate_id": str(candidate_id),
            "channel": "email",
            "variables": {"candidate_name": "Alice"},
            "to_address": "ks-candidate@example.com",
            "from_address": "noreply@truematch.io",
            "from_name": "TrueMatch",
        },
        created_by_id=user.id,
        db=db,
    )
    await db.commit()
    return pending_action


class TestKillSwitch:
    async def test_company_outreach_enabled_by_default(self, db: AsyncSession):
        company = Company(name="KS Default Co")
        db.add(company)
        await db.flush()
        assert company.outreach_enabled is True

    async def test_switch_endpoint_round_trip(
        self, db: AsyncSession, user: User, company
    ):
        user.company_id = company.id
        await db.commit()

        me = await get_current_company(user, db)
        assert me.outreach_enabled is True

        updated = await set_outreach_switch(
            OutreachSwitchUpdate(outreach_enabled=False), user, db
        )
        assert updated.outreach_enabled is False

        me = await get_current_company(user, db)
        assert me.outreach_enabled is False

        updated = await set_outreach_switch(
            OutreachSwitchUpdate(outreach_enabled=True), user, db
        )
        assert updated.outreach_enabled is True

    async def test_kill_switch_blocks_execution_before_send(
        self, db: AsyncSession, user: User, company
    ):
        company.outreach_enabled = False
        await db.commit()

        pending_action = await _setup_approved_action(db, user, company)

        with patch(
            "app.services.outreach_action_handler.get_channel"
        ) as mock_get_channel:
            mock_provider = AsyncMock()
            mock_provider.is_configured.return_value = True
            mock_provider.send.return_value = SendResult(
                success=True, message_id="msg-should-not-send", error=None
            )
            mock_get_channel.return_value = mock_provider

            await PendingActionService.approve_action(
                action_id=pending_action.id,
                approved_by_id=user.id,
                payload_edits=None,
                tenant_id=company.id,
                db=db,
            )
            await db.commit()

            executor_action = {
                "id": str(pending_action.id),
                "type": "outreach",
                "parameters": pending_action.payload.get(
                    "parameters", pending_action.payload
                ),
                "context": {"pending_action_id": str(pending_action.id)},
            }
            executed = await ActionExecutor.execute_actions(
                [executor_action], user, db, autonomous=True, approved=True
            )

            assert executed[0]["result"]["status"] == "blocked"
            assert "kill switch" in executed[0]["result"]["reason"]
            mock_provider.send.assert_not_called()

        stmt = select(PendingAction).where(PendingAction.id == pending_action.id)
        result = await db.execute(stmt)
        updated_action = result.scalar_one()
        assert updated_action.status == PendingActionStatus.approved
