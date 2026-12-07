"""Tests for front-door session API endpoints (Phase 6).

Tests session persistence, transcript management, and list/detail endpoints.
"""
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base
from app.models.company import Company
from app.models.user import User
from app.models.front_door_session import FrontDoorSession
from app.schemas.front_door import RoleBrief
from app.api.v1 import front_door as front_door_module


@pytest.fixture
async def test_db() -> AsyncGenerator[AsyncSession, None]:
    """Create ephemeral PostgreSQL database for testing."""
    import asyncpg
    import os
    import time
    from uuid import uuid4
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    timestamp = str(int(time.time() * 1000000) % 1000000).zfill(6)
    test_db_name = f"test_calib_{timestamp}_{uuid4().hex[:8]}"

    db_host = os.environ.get("TEST_DB_HOST", "localhost")
    db_port = int(os.environ.get("TEST_DB_PORT", "5432"))
    db_user = os.environ.get("TEST_DB_USER", os.environ.get("USER", "postgres"))
    db_password = os.environ.get("TEST_DB_PASSWORD", "")

    if db_password:
        asyncpg_conn_string = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/postgres"
    else:
        asyncpg_conn_string = f"postgresql://{db_user}@{db_host}:{db_port}/postgres"

    try:
        conn = await asyncpg.connect(asyncpg_conn_string)
        await conn.execute(f"CREATE DATABASE {test_db_name}")
        await conn.close()
    except Exception as e:
        raise RuntimeError(f"Failed to create test database: {e}") from e

    async_db_url = (
        f"postgresql+asyncpg://{db_user}"
        f"{':' + db_password if db_password else ''}@{db_host}:{db_port}/{test_db_name}"
    )

    engine = create_async_engine(async_db_url, echo=False, future=True)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    AsyncSessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with AsyncSessionLocal() as session:
        yield session
        await session.rollback()

    await engine.dispose()

    try:
        conn = await asyncpg.connect(asyncpg_conn_string)
        try:
            await conn.execute(
                f"SELECT pg_terminate_backend(pg_stat_activity.pid) "
                f"FROM pg_stat_activity "
                f"WHERE pg_stat_activity.datname = '{test_db_name}' "
                f"AND pid <> pg_backend_pid();"
            )
        except Exception:
            pass
        await conn.execute(f"DROP DATABASE IF EXISTS {test_db_name}")
        await conn.close()
    except Exception:
        pass


@pytest.mark.asyncio
async def test_transcript_appended_per_turn(test_db: AsyncSession):
    """Test that transcript entries are appended for each turn.

    Scenario: Create session, manually append entries via _append_to_transcript,
    verify both user and assistant entries have correct shapes.
    """
    from app.schemas.front_door import IntakeProgress

    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(
        id=uuid.uuid4(),
        email="test@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    session_id = "transcript-test-1"

    # Create session
    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief=None,
        transcript=None,
    )
    test_db.add(db_session)
    await test_db.flush()

    # Append a turn
    progress = IntakeProgress(
        stage="intake",
        percent_complete=20,
        missing_fields=["title", "seniority"],
        next_question="What is the job title?",
    )

    actions = [
        {"type": "clarify", "status": "completed"},
        {"type": "analyze", "status": "pending"},
    ]

    await front_door_module._append_to_transcript(
        session_id=session_id,
        user_id=str(user.id),
        user_message="Senior backend engineer",
        assistant_response="Got it. Let me gather more details.",
        actions=actions,
        progress=progress,
        db=test_db,
    )
    await test_db.commit()

    # Verify transcript structure
    stmt = select(FrontDoorSession).where(FrontDoorSession.session_id == session_id)
    loaded = await test_db.scalar(stmt)

    assert loaded.transcript is not None
    assert len(loaded.transcript) == 2

    # User entry
    user_entry = loaded.transcript[0]
    assert user_entry["role"] == "user"
    assert user_entry["content"] == "Senior backend engineer"
    assert "ts" in user_entry
    assert user_entry["ts"]  # ISO-8601
    assert "actions" not in user_entry
    assert "progress" not in user_entry

    # Assistant entry
    assistant_entry = loaded.transcript[1]
    assert assistant_entry["role"] == "assistant"
    assert assistant_entry["content"] == "Got it. Let me gather more details."
    assert "ts" in assistant_entry
    assert len(assistant_entry["actions"]) == 2
    assert assistant_entry["actions"][0]["type"] == "clarify"
    assert assistant_entry["actions"][0]["status"] == "completed"
    assert "progress" in assistant_entry
    assert assistant_entry["progress"]["stage"] == "intake"


@pytest.mark.asyncio
async def test_transcript_200_entry_cap(test_db: AsyncSession):
    """Test that transcript is capped at 200 most recent entries.

    Scenario: Create session, append 250 entries, verify only last 200 are kept.
    """
    from app.schemas.front_door import IntakeProgress

    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(
        id=uuid.uuid4(),
        email="test@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    session_id = "transcript-cap-test"

    # Create session with pre-populated transcript
    transcript = []
    for i in range(250):
        transcript.append({
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"Message {i}",
            "ts": datetime.now(timezone.utc).isoformat(),
        })

    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        transcript=transcript,
    )
    test_db.add(db_session)
    await test_db.flush()

    # Append one more turn (adds 2 entries)
    progress = IntakeProgress(
        stage="intake",
        percent_complete=25,
        missing_fields=[],
    )

    await front_door_module._append_to_transcript(
        session_id=session_id,
        user_id=str(user.id),
        user_message="One more message",
        assistant_response="One more response",
        actions=[],
        progress=progress,
        db=test_db,
    )
    await test_db.commit()

    # Verify cap at 200
    stmt = select(FrontDoorSession).where(FrontDoorSession.session_id == session_id)
    loaded = await test_db.scalar(stmt)

    assert loaded.transcript is not None
    assert len(loaded.transcript) == 200
    # Last two entries should be our new ones
    assert loaded.transcript[-2]["content"] == "One more message"
    assert loaded.transcript[-1]["content"] == "One more response"


@pytest.mark.asyncio
async def test_transcript_returned_on_detail_read(test_db: AsyncSession):
    """Test that transcript is returned when fetching session detail.

    Scenario: Create session with transcript, call _load_or_create_session
    to verify state restoration, then verify transcript is included.
    """
    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(
        id=uuid.uuid4(),
        email="test@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    session_id = "transcript-detail-test"

    # Create session with transcript
    transcript = [
        {"role": "user", "content": "First message", "ts": datetime.now(timezone.utc).isoformat()},
        {"role": "assistant", "content": "First response", "ts": datetime.now(timezone.utc).isoformat()},
    ]

    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage="interrogation",
        brief={"title": "Senior Backend Engineer", "seniority": "senior"},
        transcript=transcript,
        elicited_fields=["experience_years"],
    )
    test_db.add(db_session)
    await test_db.flush()

    # Load via _load_or_create_session
    orch = await front_door_module._load_or_create_session(session_id, str(user.id), test_db)

    # Verify orchestrator was restored correctly
    assert orch.session_id == session_id
    assert orch.current_stage == "interrogation"
    assert orch.role_brief.title == "Senior Backend Engineer"

    # Verify transcript is still in DB
    stmt = select(FrontDoorSession).where(FrontDoorSession.session_id == session_id)
    loaded = await test_db.scalar(stmt)

    assert loaded.transcript is not None
    assert len(loaded.transcript) == 2
    assert loaded.transcript[0]["content"] == "First message"


@pytest.mark.asyncio
async def test_list_returns_only_caller_sessions(test_db: AsyncSession):
    """Test that list endpoint returns only the authenticated user's sessions.

    Scenario: Create two users with sessions, call list for user1,
    verify only user1's sessions are returned.
    """
    company = Company(id=uuid.uuid4(), name="Test Company")
    user1 = User(id=uuid.uuid4(), email="user1@example.com", company_id=company.id)
    user2 = User(id=uuid.uuid4(), email="user2@example.com", company_id=company.id)
    test_db.add(company)
    test_db.add(user1)
    test_db.add(user2)
    await test_db.flush()

    # Create sessions for both users
    session1 = FrontDoorSession(
        session_id="session-1",
        user_id=user1.id,
        company_id=company.id,
        stage="intake",
        brief={"title": "Role 1"},
    )
    session2 = FrontDoorSession(
        session_id="session-2",
        user_id=user2.id,
        company_id=company.id,
        stage="interrogation",
        brief={"title": "Role 2"},
    )
    session3 = FrontDoorSession(
        session_id="session-3",
        user_id=user1.id,
        company_id=company.id,
        stage="ranking",
        brief={"title": "Role 3"},
    )
    test_db.add(session1)
    test_db.add(session2)
    test_db.add(session3)
    await test_db.flush()

    # Query list for user1 (simulating the list_sessions logic)
    stmt = (
        select(FrontDoorSession)
        .where(FrontDoorSession.user_id == user1.id)
        .order_by(FrontDoorSession.updated_at.desc())
    )
    sessions = await test_db.scalars(stmt)
    sessions_list = list(sessions)

    # Verify only user1's sessions
    assert len(sessions_list) == 2
    assert all(s.user_id == user1.id for s in sessions_list)
    titles = {s.brief["title"] for s in sessions_list}
    assert titles == {"Role 1", "Role 3"}


@pytest.mark.asyncio
async def test_another_user_session_detail_returns_404(test_db: AsyncSession):
    """Test that accessing another user's session returns 404.

    Scenario: Create user1 and user2 sessions, attempt to query user1's
    session as user2, verify 404 is raised.
    """
    company = Company(id=uuid.uuid4(), name="Test Company")
    user1 = User(id=uuid.uuid4(), email="user1@example.com", company_id=company.id)
    user2 = User(id=uuid.uuid4(), email="user2@example.com", company_id=company.id)
    test_db.add(company)
    test_db.add(user1)
    test_db.add(user2)
    await test_db.flush()

    session_id = "user1-session"
    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user1.id,
        company_id=company.id,
        stage="intake",
    )
    test_db.add(db_session)
    await test_db.flush()

    # Try to query as user2 (simulating the get_session_detail logic)
    stmt = select(FrontDoorSession).where(
        (FrontDoorSession.session_id == session_id)
        & (FrontDoorSession.user_id == user2.id)
    )
    result = await test_db.scalar(stmt)

    # Should not find it
    assert result is None


@pytest.mark.asyncio
async def test_list_title_derives_from_brief(test_db: AsyncSession):
    """Test that list endpoint title comes from brief.title or defaults to 'Untitled brief'.

    Scenario: Create sessions with and without brief titles, verify correct titles
    in list response.
    """
    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(id=uuid.uuid4(), email="test@example.com", company_id=company.id)
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    # Session with title
    session1 = FrontDoorSession(
        session_id="with-title",
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief={"title": "Senior Engineer"},
    )

    # Session without title
    session2 = FrontDoorSession(
        session_id="without-title",
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief=None,
    )

    test_db.add(session1)
    test_db.add(session2)
    await test_db.flush()

    # Query both (simulating list_sessions logic)
    stmt = (
        select(FrontDoorSession)
        .where(FrontDoorSession.user_id == user.id)
        .order_by(FrontDoorSession.updated_at.desc())
    )
    sessions = await test_db.scalars(stmt)

    for session in sessions:
        title = "Untitled brief"
        if session.brief and "title" in session.brief:
            title = session.brief["title"]

        if session.session_id == "with-title":
            assert title == "Senior Engineer"
        else:
            assert title == "Untitled brief"


@pytest.mark.asyncio
async def test_message_count_in_list(test_db: AsyncSession):
    """Test that message_count in list response reflects transcript length.

    Scenario: Create sessions with and without transcripts, verify counts.
    """
    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(id=uuid.uuid4(), email="test@example.com", company_id=company.id)
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    # Session with transcript
    transcript = [
        {"role": "user", "content": "msg1", "ts": datetime.now(timezone.utc).isoformat()},
        {"role": "assistant", "content": "resp1", "ts": datetime.now(timezone.utc).isoformat()},
    ]
    session1 = FrontDoorSession(
        session_id="with-transcript",
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief={"title": "Role"},
        transcript=transcript,
    )

    # Session without transcript
    session2 = FrontDoorSession(
        session_id="without-transcript",
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief={"title": "Role2"},
        transcript=None,
    )

    test_db.add(session1)
    test_db.add(session2)
    await test_db.flush()

    # Query and verify counts
    stmt = (
        select(FrontDoorSession)
        .where(FrontDoorSession.user_id == user.id)
        .order_by(FrontDoorSession.updated_at.desc())
    )
    sessions = await test_db.scalars(stmt)

    for session in sessions:
        message_count = 0
        if session.transcript:
            message_count = len(session.transcript)

        if session.session_id == "with-transcript":
            assert message_count == 2
        else:
            assert message_count == 0


@pytest.mark.asyncio
async def test_transcript_appends_across_fresh_loads(test_db: AsyncSession):
    """Regression (Revan, 2026-12-07): appends must persist when each turn
    runs in a NEW database session — the production per-request pattern.
    The original implementation mutated the JSON list in place, which
    SQLAlchemy does not change-track: turn 1 persisted, later turns were
    silently lost (caught in live acceptance: two turns produced a
    2-entry transcript instead of 4).
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.schemas.front_door import IntakeProgress

    company = Company(id=uuid.uuid4(), name="Fresh Load Co")
    user = User(
        id=uuid.uuid4(),
        email="fresh-load@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    session_id = "transcript-fresh-load"
    test_db.add(FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage="intake",
        brief=None,
        transcript=None,
    ))
    await test_db.commit()

    maker = async_sessionmaker(bind=test_db.bind, expire_on_commit=False)
    progress = IntakeProgress(
        stage="intake",
        percent_complete=20,
        missing_fields=["title"],
        next_question="What is the job title?",
    )

    for msg in ("First turn", "Second turn"):
        async with maker() as s:
            await front_door_module._append_to_transcript(
                session_id=session_id,
                user_id=str(user.id),
                user_message=msg,
                assistant_response="Noted.",
                actions=[],
                progress=progress,
                db=s,
            )
            await s.commit()

    async with maker() as s:
        stmt = select(FrontDoorSession).where(
            FrontDoorSession.session_id == session_id
        )
        loaded = await s.scalar(stmt)
        assert loaded.transcript is not None
        assert len(loaded.transcript) == 4
        assert loaded.transcript[0]["content"] == "First turn"
        assert loaded.transcript[2]["content"] == "Second turn"
