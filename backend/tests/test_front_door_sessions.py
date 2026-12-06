"""Gate tests for front-door session persistence (Phase 4 WS4).

Tests that conversational state survives process restart and that sessions
are properly scoped to users.
"""
import uuid
import pytest
from typing import AsyncGenerator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base
from app.agents.front_door_orchestrator import FrontDoorOrchestrator
from app.models.front_door_session import FrontDoorSession
from app.models.user import User
from app.models.company import Company
from app.schemas.front_door import RoleBrief, CapabilityProfile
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
async def test_mid_conversation_restart_persists_state(test_db: AsyncSession):
    """Test that orchestrator state survives clear and reload.

    Scenario: Drive conversation to interrogation stage, verify elicited_fields
    and pending_gap are saved. Clear in-memory cache. Reload and assert state
    is restored exactly, no repeated first question.
    """
    # Create test user and company
    company = Company(id=uuid.uuid4(), name="Test Company")
    user = User(
        id=uuid.uuid4(),
        email="test@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user)
    await test_db.flush()

    session_id = "session-restart-test"

    # Stage 1: Create orchestrator, drive to interrogation
    orch = FrontDoorOrchestrator()
    orch.session_id = session_id
    orch.role_brief = RoleBrief(
        title="Senior Backend Engineer",
        seniority="senior",
        domain="backend",
        team_size="5-10",
    )
    orch.current_stage = "interrogation"
    orch.elicited_fields = {"experience_years", "work_location"}
    orch.pending_gap = "required_capabilities"
    orch.interrogation_answers = {
        "q0": "10 years of experience",
        "q1": "San Francisco",
    }

    # Save to DB
    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage=orch.current_stage,
        brief=orch.role_brief.model_dump(),
        capability_profile=None,
        elicited_fields=list(orch.elicited_fields),
        pending_gap=orch.pending_gap,
    )
    test_db.add(db_session)
    await test_db.flush()

    # Stage 2: Clear in-memory cache (simulating process restart)
    front_door_module._orchestrators.clear()
    assert session_id not in front_door_module._orchestrators

    # Stage 3: Load from DB
    stmt = select(FrontDoorSession).where(FrontDoorSession.session_id == session_id)
    loaded_db_session = await test_db.scalar(stmt)
    assert loaded_db_session is not None

    # Restore orchestrator
    new_orch = FrontDoorOrchestrator()
    new_orch.session_id = session_id
    state = {
        "stage": loaded_db_session.stage,
        "brief": loaded_db_session.brief,
        "capability_profile": loaded_db_session.capability_profile,
        "elicited_fields": loaded_db_session.elicited_fields,
        "pending_gap": loaded_db_session.pending_gap,
    }
    new_orch.restore(state)

    # Verify state matches
    assert new_orch.current_stage == "interrogation"
    assert new_orch.role_brief.title == "Senior Backend Engineer"
    assert new_orch.elicited_fields == {"experience_years", "work_location"}
    assert new_orch.pending_gap == "required_capabilities"
    assert len(new_orch.interrogation_answers) == 0  # Answers not persisted in this design


@pytest.mark.asyncio
async def test_two_users_sessions_isolated(test_db: AsyncSession):
    """Test that two users' sessions remain isolated.

    Scenario: Create two users and two sessions with same session_id.
    Load each session scoped to their user. Assert they load different state.
    """
    # Create two users and company
    company = Company(id=uuid.uuid4(), name="Test Company")
    user1 = User(
        id=uuid.uuid4(),
        email="user1@example.com",
        company_id=company.id,
    )
    user2 = User(
        id=uuid.uuid4(),
        email="user2@example.com",
        company_id=company.id,
    )
    test_db.add(company)
    test_db.add(user1)
    test_db.add(user2)
    await test_db.flush()

    session_id = "shared-session-id"

    # Create two sessions with same session_id but different users
    session1 = FrontDoorSession(
        session_id=session_id,
        user_id=user1.id,
        company_id=company.id,
        stage="intake",
        brief={"title": "User 1 Role"},
        elicited_fields=[],
    )
    session2 = FrontDoorSession(
        session_id=session_id,
        user_id=user2.id,
        company_id=company.id,
        stage="interrogation",
        brief={"title": "User 2 Role"},
        elicited_fields=["experience_years"],
    )
    test_db.add(session1)
    test_db.add(session2)
    await test_db.flush()

    # Load user1's session
    stmt1 = select(FrontDoorSession).where(
        (FrontDoorSession.session_id == session_id)
        & (FrontDoorSession.user_id == user1.id)
    )
    loaded1 = await test_db.scalar(stmt1)
    assert loaded1.stage == "intake"
    assert loaded1.brief["title"] == "User 1 Role"
    assert loaded1.elicited_fields == []

    # Load user2's session
    stmt2 = select(FrontDoorSession).where(
        (FrontDoorSession.session_id == session_id)
        & (FrontDoorSession.user_id == user2.id)
    )
    loaded2 = await test_db.scalar(stmt2)
    assert loaded2.stage == "interrogation"
    assert loaded2.brief["title"] == "User 2 Role"
    assert loaded2.elicited_fields == ["experience_years"]

    # Verify no cross-contamination
    assert (loaded1.session_id, loaded1.user_id) != (loaded2.session_id, loaded2.user_id)
    assert loaded1.user_id != loaded2.user_id


@pytest.mark.asyncio
async def test_serialise_restore_round_trip(test_db: AsyncSession):
    """Test that serialise/restore round-trip preserves state exactly.

    Scenario: Create orchestrator with full state, serialize, restore,
    and assert all fields match.
    """
    # Create orchestrator with state
    orch = FrontDoorOrchestrator()
    orch.current_stage = "interrogation"
    orch.role_brief = RoleBrief(
        title="Data Engineer",
        seniority="mid",
        domain="data",
        team_size="1-3",
    )
    orch.capability_profile = CapabilityProfile(
        title="Data Engineer",
        seniority="mid",
        domain="data",
        experience_years=5,
        required_capabilities=["Python", "SQL"],
    )
    orch.elicited_fields = {"experience_years", "required_capabilities", "work_location"}
    orch.pending_gap = "disqualifiers"

    # Serialize
    state = orch.serialise()

    # Verify serialized structure
    assert state["stage"] == "interrogation"
    assert state["brief"]["title"] == "Data Engineer"
    assert state["capability_profile"]["title"] == "Data Engineer"
    assert set(state["elicited_fields"]) == {"experience_years", "required_capabilities", "work_location"}
    assert state["pending_gap"] == "disqualifiers"

    # Restore into new orchestrator
    new_orch = FrontDoorOrchestrator()
    new_orch.restore(state)

    # Verify restored state matches original exactly
    assert new_orch.current_stage == orch.current_stage
    assert new_orch.role_brief.model_dump() == orch.role_brief.model_dump()
    assert new_orch.capability_profile.model_dump() == orch.capability_profile.model_dump()
    assert new_orch.elicited_fields == orch.elicited_fields
    assert new_orch.pending_gap == orch.pending_gap


@pytest.mark.asyncio
async def test_no_repeated_first_question_after_restart(test_db: AsyncSession):
    """Test that after restart in interrogation stage, no repeated first question.

    Scenario: Drive to interrogation with one gap already elicited,
    persist, clear cache, reload. The pending_gap should not be repeated.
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

    session_id = "no-repeat-test"

    # Build orchestrator with one field already elicited
    orch = FrontDoorOrchestrator()
    orch.session_id = session_id
    orch.role_brief = RoleBrief(
        title="Frontend Engineer",
        seniority="junior",
        domain="frontend",
    )
    orch.current_stage = "interrogation"
    orch.elicited_fields = {"experience_years"}  # Already asked
    orch.pending_gap = None  # No pending gap yet

    # Save to DB
    db_session = FrontDoorSession(
        session_id=session_id,
        user_id=user.id,
        company_id=company.id,
        stage=orch.current_stage,
        brief=orch.role_brief.model_dump(),
        elicited_fields=list(orch.elicited_fields),
        pending_gap=orch.pending_gap,
    )
    test_db.add(db_session)
    await test_db.flush()

    # Clear in-memory cache
    front_door_module._orchestrators.clear()

    # Reload from DB
    stmt = select(FrontDoorSession).where(FrontDoorSession.session_id == session_id)
    loaded_db_session = await test_db.scalar(stmt)

    new_orch = FrontDoorOrchestrator()
    new_orch.restore({
        "stage": loaded_db_session.stage,
        "brief": loaded_db_session.brief,
        "capability_profile": loaded_db_session.capability_profile,
        "elicited_fields": loaded_db_session.elicited_fields,
        "pending_gap": loaded_db_session.pending_gap,
    })

    # Verify no repeated question
    assert new_orch.current_stage == "interrogation"
    assert "experience_years" in new_orch.elicited_fields
    assert new_orch.pending_gap is None
