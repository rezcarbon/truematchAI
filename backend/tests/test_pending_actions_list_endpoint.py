"""Gate test: the company pending-action queue endpoint (Phase 5 store)."""
from uuid import uuid4

import pytest

from app.api.v1.chat_actions import list_company_pending_actions
from app.models.company import Company
from app.services.pending_action_service import PendingActionService

pytestmark = pytest.mark.asyncio


async def test_pending_actions_list_is_company_scoped(db, company, user):
    mine = await PendingActionService.create_pending_action(
        tenant_id=company.id, action_type="outreach", tier="A2",
        payload={"candidate_id": str(uuid4())}, created_by_id=user.id, db=db,
    )
    other_company = Company(name="Other Co")
    db.add(other_company)
    await db.flush()
    await PendingActionService.create_pending_action(
        tenant_id=other_company.id, action_type="outreach", tier="A2",
        payload={"candidate_id": str(uuid4())}, created_by_id=user.id, db=db,
    )
    await db.commit()

    rows = await list_company_pending_actions(None, user, db)
    ids = [r["id"] for r in rows]
    assert str(mine.id) in ids
    assert len(rows) == 1
    row = rows[0]
    assert row["action_type"] == "outreach"
    assert row["tier"] == "A2"
    assert row["status"] == "pending"
    assert row["payload_version"] == 1


async def test_pending_actions_list_status_filter(db, company, user):
    await PendingActionService.create_pending_action(
        tenant_id=company.id, action_type="outreach", tier="A2",
        payload={"candidate_id": str(uuid4())}, created_by_id=user.id, db=db,
    )
    await db.commit()
    assert len(await list_company_pending_actions("pending", user, db)) == 1
    assert len(await list_company_pending_actions("approved", user, db)) == 0
