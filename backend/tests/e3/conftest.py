"""Pytest fixtures for E-3 (winner extraction) tests."""
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserRole
from app.models.resume import Resume


@pytest.fixture
def golden_panel_data() -> list[dict]:
    """Load golden panel candidate specs from fixture file."""
    fixture_path = Path(__file__).parent.parent / "fixtures" / "golden_panel.json"
    with open(fixture_path) as f:
        return json.load(f)


@pytest.fixture
async def golden_panel(db_session: AsyncSession, golden_panel_data: list[dict]):
    """
    Seed golden panel candidates into test DB.

    Yields dict mapping candidate name to (user_id, resume_id, expected_rank, expected_score).
    Cleans up created users and resumes on teardown.
    """
    from sqlalchemy import delete

    candidates = {}
    created_user_ids = []

    for spec in golden_panel_data:
        user = User(
            id=uuid.uuid4(),
            email=spec["email"],
            role=UserRole.candidate,
            company_id=None,
        )
        db_session.add(user)
        await db_session.flush()
        created_user_ids.append(user.id)

        resume = Resume(
            id=uuid.uuid4(),
            user_id=user.id,
            parsed_data=spec.get("parsed_data"),
            raw_narrative=spec["resume_text"],
            supplementary={
                "extracted_text": spec["resume_text"],
            },
        )
        db_session.add(resume)
        await db_session.flush()

        candidates[spec["name"]] = {
            "user_id": user.id,
            "resume_id": resume.id,
            "email": spec["email"],
            "expected_rank": spec.get("expected_rank"),
            "expected_winner_signals_score": spec.get("expected_winner_signals_score", 0.5),
        }

    await db_session.commit()

    yield candidates

    # Cleanup: Delete created users and resumes
    for user_id in created_user_ids:
        await db_session.execute(delete(Resume).where(Resume.user_id == user_id))
        await db_session.execute(delete(User).where(User.id == user_id))
    await db_session.commit()
