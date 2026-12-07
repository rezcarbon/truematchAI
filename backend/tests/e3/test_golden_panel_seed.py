"""Tests for golden panel seeding."""
import pytest
from sqlalchemy import select

from app.models.resume import Resume
from app.models.user import User


@pytest.mark.asyncio
async def test_golden_panel_creates_candidates(golden_panel, golden_panel_data):
    """Test that golden panel fixture creates 8 unique candidates."""
    assert len(golden_panel) == len(golden_panel_data)
    assert len(golden_panel) == 8


@pytest.mark.asyncio
async def test_golden_panel_no_duplicate_emails(db_session, golden_panel):
    """Test that golden panel has no duplicate emails."""
    stmt = select(User)
    users = (await db_session.scalars(stmt)).all()
    emails = [u.email for u in users if any(c["email"] == u.email for c in golden_panel.values())]
    assert len(emails) == len(set(emails)), "Duplicate emails found"


@pytest.mark.asyncio
async def test_golden_panel_resume_text_stored(db_session, golden_panel):
    """Test that resume text is stored in supplementary['extracted_text']."""
    for name, data in golden_panel.items():
        resume = await db_session.get(Resume, data["resume_id"])
        assert resume is not None
        assert resume.supplementary is not None
        assert "extracted_text" in resume.supplementary
        assert len(resume.supplementary["extracted_text"]) > 0
        assert name in resume.supplementary["extracted_text"]


@pytest.mark.asyncio
async def test_golden_panel_retrievable_by_user_id(db_session, golden_panel):
    """Test that resumes are retrievable by user_id."""
    for name, data in golden_panel.items():
        stmt = select(Resume).where(Resume.user_id == data["user_id"])
        resume = (await db_session.scalars(stmt)).first()
        assert resume is not None
        assert resume.id == data["resume_id"]


@pytest.mark.asyncio
async def test_golden_panel_expected_ranks_set(golden_panel, golden_panel_data):
    """Test that expected ranks are defined for all candidates."""
    for spec in golden_panel_data:
        name = spec["name"]
        assert name in golden_panel
        assert golden_panel[name]["expected_rank"] is not None
        assert golden_panel[name]["expected_winner_signals_score"] > 0
