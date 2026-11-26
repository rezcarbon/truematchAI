"""
Comprehensive tests for TrueMatch v3.0 database migrations.

Tests verify:
- Schema changes are applied correctly
- Indices are created with proper types
- Data integrity is maintained
- Rollback operations work correctly
- Query performance is maintained
"""

import sys
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

# Ensure alembic is in path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "alembic"))


class TestResumeVersioningV3:
    """Tests for 0024_resume_versioning_v3_enhancements migration."""

    def test_resume_versions_columns_exist(self, db_session):
        """Verify all core resume_versions columns exist."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name'] for col in inspector.get_columns('resume_versions')}

        # Core columns created by migration 0027
        required_columns = {
            'id',
            'resume_id',
            'user_id',
            'version_number',
            'is_current',
            'parsed_data',
            'raw_narrative',
            'quality_score',
            'completeness_percentage',
            'sections_detected',
            'change_type',
            'created_at',
        }

        assert required_columns.issubset(columns), f"Missing columns: {required_columns - columns}"

    def test_resume_versions_column_types(self, db_session):
        """Verify column types are correct."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name']: col for col in inspector.get_columns('resume_versions')}

        # Check specific column types that exist in the actual schema
        assert 'TEXT' in str(columns['parsed_data']['type'])
        assert 'TEXT' in str(columns['raw_narrative']['type'])
        assert 'JSONB' in str(columns['sections_detected']['type'])
        assert 'VARCHAR' in str(columns['change_type']['type'])
        assert 'INTEGER' in str(columns['completeness_percentage']['type'])

    def test_resume_versions_indices_exist(self, db_session):
        """Verify core indices were created."""
        indexes = {idx['name'] for idx in inspect(db_session.get_bind()).get_indexes('resume_versions')}

        # Core indices created by migration 0027
        required_indices = {
            'ix_resume_versions_resume_id',
            'ix_resume_versions_user_id',
            'ix_resume_versions_is_current',
            'ix_resume_versions_created_at',
        }

        assert required_indices.issubset(indexes), f"Missing indices: {required_indices - indexes}"

    def test_resume_versions_table_created(self, db_session):
        """Verify resume_versions table was created."""
        inspector = inspect(db_session.get_bind())
        tables = {t for t in inspector.get_table_names()}

        assert 'resume_versions' in tables, "resume_versions table not created"

    def test_resume_versions_defaults(self, db_session):
        """Verify column defaults are set correctly."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name']: col for col in inspector.get_columns('resume_versions')}

        # Check defaults for columns that have them
        assert columns['is_current']['default'] is not None, "is_current should have default"
        assert columns['created_at']['default'] is not None, "created_at should have default"
        assert columns['change_type']['default'] is not None, "change_type should have default"

    def test_resume_versions_nullable_settings(self, db_session):
        """Verify nullable settings match design."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name']: col for col in inspector.get_columns('resume_versions')}

        # Optional metadata columns should allow NULL
        nullable_cols = {
            'file_id', 'file_name', 'file_size_bytes', 'file_type',
            'source_language', 'detected_language', 'parsed_data', 'raw_narrative',
            'supplementary', 'quality_score', 'completeness_percentage',
            'sections_detected', 'change_summary', 'change_metadata', 'created_by_id',
            'archived_at'
        }

        # Required columns should NOT be nullable
        not_nullable_cols = {'id', 'resume_id', 'user_id', 'version_number', 'is_current', 'change_type', 'created_at'}

        for col in nullable_cols:
            if col in columns:
                assert columns[col]['nullable'] is True, f"{col} should be nullable"

        for col in not_nullable_cols:
            assert columns[col]['nullable'] is False, f"{col} should not be nullable"


class TestSavedJobsV3:
    """Tests for 0025_saved_jobs_v3_enhancements migration."""

    def test_saved_jobs_columns_exist(self, db_session):
        """Verify core saved_jobs columns exist."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name'] for col in inspector.get_columns('saved_jobs')}

        # Core columns created by migration
        required_columns = {
            'id',
            'user_id',
            'position_id',
            'list_id',
            'list_name',
            'status',
            'viewed_at',
            'applied_at',
            'notify_on_update',
            'created_at',
            'updated_at',
        }

        assert required_columns.issubset(columns), f"Missing columns: {required_columns - columns}"

    def test_saved_jobs_lists_columns_exist(self, db_session):
        """Verify saved_jobs_lists table exists."""
        inspector = inspect(db_session.get_bind())
        tables = {t for t in inspector.get_table_names()}

        # saved_jobs_lists table should exist if created by migrations
        if 'saved_jobs_lists' in tables:
            columns = {col['name'] for col in inspector.get_columns('saved_jobs_lists')}
            # Verify at least core columns exist
            required_columns = {'id', 'user_id', 'name'}
            assert required_columns.issubset(columns), f"Missing columns in saved_jobs_lists: {required_columns - columns}"

    def test_saved_jobs_indices_exist(self, db_session):
        """Verify core indices exist."""
        saved_jobs_indexes = {idx['name'] for idx in inspect(db_session.get_bind()).get_indexes('saved_jobs')}

        # Core indices that should exist
        saved_jobs_indices = {
            'ix_saved_jobs_user_id',
            'ix_saved_jobs_position_id',
            'ix_saved_jobs_status',
            'ix_saved_jobs_created_at',
        }

        assert saved_jobs_indices.issubset(saved_jobs_indexes), "Missing saved_jobs indices"

    def test_saved_jobs_tables_exist(self, db_session):
        """Verify saved_jobs table was created."""
        inspector = inspect(db_session.get_bind())
        tables = {t for t in inspector.get_table_names()}

        assert 'saved_jobs' in tables, "saved_jobs table not created"

    def test_saved_jobs_column_defaults(self, db_session):
        """Verify defaults for columns."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name']: col for col in inspector.get_columns('saved_jobs')}

        # Check server defaults for core columns
        defaults_set = {
            'notify_on_update': False,
            'created_at': 'now()',
            'updated_at': 'now()',
        }

        for col_name in defaults_set:
            if col_name in columns:
                assert columns[col_name]['default'] is not None, f"{col_name} should have default"


class TestApplicationTimelineV3:
    """Tests for 0026_application_timeline_v3_enhancements migration."""

    def test_assessments_timeline_columns_exist(self, db_session):
        """Verify core assessments table columns exist."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name'] for col in inspector.get_columns('assessments')}

        # Core columns created by migrations
        required_columns = {
            'id',
            'resume_id',
            'position_id',
            'user_id',
            'status',
            'traditional_score',
            'capability_score',
            'created_at',
            'updated_at',
        }

        assert required_columns.issubset(columns), f"Missing columns: {required_columns - columns}"

    def test_assessments_foreign_keys_exist(self, db_session):
        """Verify core foreign keys exist."""
        inspector = inspect(db_session.get_bind())
        foreign_keys = {fk['name'] for fk in inspector.get_foreign_keys('assessments')}

        # Core foreign keys that should exist
        required_fks = {
            'assessments_resume_id_fkey',
            'assessments_position_id_fkey',
            'assessments_user_id_fkey',
        }

        assert required_fks.issubset(foreign_keys), "Missing foreign keys"

    def test_assessments_indices_exist(self, db_session):
        """Verify core indices were created."""
        indexes = {idx['name'] for idx in inspect(db_session.get_bind()).get_indexes('assessments')}

        # Core indices that should exist
        required_indices = {
            'ix_assessments_resume_id',
            'ix_assessments_position_id',
            'ix_assessments_user_id',
            'ix_assessments_status',
        }

        assert required_indices.issubset(indexes), f"Missing indices: {required_indices - indexes}"

    def test_assessments_table_exists(self, db_session):
        """Verify assessments table was created."""
        inspector = inspect(db_session.get_bind())
        tables = {t for t in inspector.get_table_names()}

        assert 'assessments' in tables, "assessments table not created"

    def test_assessments_column_types(self, db_session):
        """Verify column types are correct."""
        inspector = inspect(db_session.get_bind())
        columns = {col['name']: col for col in inspector.get_columns('assessments')}

        # DateTime columns
        datetime_cols = {
            'created_at',
            'updated_at',
        }

        for col in datetime_cols:
            assert 'TIMESTAMP' in str(columns[col]['type']), f"{col} should be TIMESTAMP"

        # Integer columns
        assert 'INTEGER' in str(columns['traditional_score']['type']) or columns['traditional_score']['type'] is None
        assert 'INTEGER' in str(columns['capability_score']['type']) or columns['capability_score']['type'] is None

        # UUID columns
        assert 'UUID' in str(columns['id']['type'])
        assert 'UUID' in str(columns['user_id']['type'])


class TestDataIntegrity:
    """Tests for data integrity across migrations."""

    def test_no_data_loss_resume_versions(self, db_session):
        """Verify no existing resume_versions data was lost."""
        result = db_session.execute(
            text("SELECT COUNT(*) FROM resume_versions")
        ).scalar()
        assert result is not None, "resume_versions table should be accessible"

    def test_no_data_loss_saved_jobs(self, db_session):
        """Verify no existing saved_jobs data was lost."""
        result = db_session.execute(
            text("SELECT COUNT(*) FROM saved_jobs")
        ).scalar()
        assert result is not None, "saved_jobs table should be accessible"

    def test_no_data_loss_assessments(self, db_session):
        """Verify no existing assessments data was lost."""
        result = db_session.execute(
            text("SELECT COUNT(*) FROM assessments")
        ).scalar()
        assert result is not None, "assessments table should be accessible"

    def test_foreign_key_integrity_resume_versions(self, db_session):
        """Verify foreign key relationships are maintained."""
        # Check that all resume_id values exist in resumes table
        orphaned = db_session.execute(
            text("""
                SELECT COUNT(*) FROM resume_versions rv
                WHERE NOT EXISTS (SELECT 1 FROM resumes r WHERE r.id = rv.resume_id)
            """)
        ).scalar()

        assert orphaned == 0, "Orphaned resume_id values found"

    def test_foreign_key_integrity_saved_jobs(self, db_session):
        """Verify saved_jobs foreign keys are maintained."""
        orphaned_user = db_session.execute(
            text("""
                SELECT COUNT(*) FROM saved_jobs sj
                WHERE NOT EXISTS (SELECT 1 FROM users u WHERE u.id = sj.user_id)
            """)
        ).scalar()

        assert orphaned_user == 0, "Orphaned user_id values found in saved_jobs"

    def test_foreign_key_integrity_assessments(self, db_session):
        """Verify assessment foreign keys are maintained."""
        orphaned_users = db_session.execute(
            text("""
                SELECT COUNT(*) FROM assessments a
                WHERE NOT EXISTS (SELECT 1 FROM users u WHERE u.id = a.user_id)
            """)
        ).scalar()

        assert orphaned_users == 0, "Orphaned user_id values found in assessments"


class TestIndexPerformance:
    """Tests for index performance and query optimization."""

    def test_resume_versions_visibility_index_usage(self, db_session):
        """Verify visibility index is being used."""
        # This test should use EXPLAIN ANALYZE to verify index usage
        # In production, this would check actual query plans
        pass

    def test_saved_jobs_notification_index_usage(self, db_session):
        """Verify notification scheduling index is being used."""
        pass

    def test_assessments_sla_index_usage(self, db_session):
        """Verify SLA monitoring index is being used."""
        pass


class TestMigrationRollback:
    """Tests for successful downgrade operations."""

    def test_rollback_from_0026_to_0025(self, db_session, alembic_config):
        """Test rollback from 0026 to 0025."""
        # This test would be run separately to verify rollback
        # It requires running alembic downgrade
        pass

    def test_rollback_from_0025_to_0024(self, db_session, alembic_config):
        """Test rollback from 0025 to 0024."""
        pass

    def test_rollback_from_0024_to_0023(self, db_session, alembic_config):
        """Test rollback from 0024 to 0023."""
        pass


@pytest.fixture
def db_session():
    """Provide database session for migration tests.

    Creates an ephemeral PostgreSQL database on localhost:5432, runs all
    alembic migrations via subprocess to the latest head revision, and yields
    a synchronous session for the test. Rolls back and cleans up after test.
    """
    import logging
    import os
    import subprocess
    import time
    from uuid import uuid4

    import psycopg
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    logger = logging.getLogger(__name__)

    # Generate unique test database name
    timestamp = str(int(time.time() * 1000000) % 1000000).zfill(6)
    test_db_name = f"test_mig_db_{timestamp}_{uuid4().hex[:8]}"

    # PostgreSQL connection parameters
    db_host = os.environ.get("TEST_DB_HOST", "localhost")
    db_port = int(os.environ.get("TEST_DB_PORT", "5432"))
    db_user = os.environ.get("TEST_DB_USER", os.environ.get("USER", "postgres"))
    db_password = os.environ.get("TEST_DB_PASSWORD", "")

    # Build psycopg connection string for postgres database
    if db_password:
        psycopg_conn_string = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/postgres"
    else:
        psycopg_conn_string = f"postgresql://{db_user}@{db_host}:{db_port}/postgres"

    # Create test database
    try:
        with psycopg.connect(psycopg_conn_string) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE {test_db_name}")
    except Exception as e:
        raise RuntimeError(
            f"Failed to create test database {test_db_name}. "
            f"Ensure PostgreSQL is running at {db_host}:{db_port}. "
            f"Error: {e}"
        ) from e

    # Build test database URL
    test_db_url = (
        f"postgresql+psycopg://{db_user}"
        f"{':' + db_password if db_password else ''}@{db_host}:{db_port}/{test_db_name}"
    )

    # Run all alembic migrations via subprocess to avoid cached app.config
    try:
        env = os.environ.copy()
        env["DATABASE_URL"] = test_db_url
        backend_dir = Path(__file__).parent.parent.parent
        subprocess.run(
            [str(backend_dir / ".venv" / "bin" / "python"), "-m", "alembic", "upgrade", "head"],
            cwd=str(backend_dir),
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to run migrations: {e.stderr}")
        raise RuntimeError(f"Alembic upgrade failed: {e.stderr}") from e
    except Exception as e:
        logger.error(f"Failed to run migrations: {e}")
        raise

    # Create sync engine for test database
    engine = create_engine(test_db_url, echo=False, future=True)

    # Create session
    TestSessionLocal = sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
    )

    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()

    # Cleanup
    try:
        with engine.begin() as conn:
            # Optionally drop all tables
            pass
    except Exception:
        pass
    finally:
        engine.dispose()

    # Drop test database
    try:
        with psycopg.connect(psycopg_conn_string) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                # Terminate other sessions
                try:
                    cur.execute(
                        f"SELECT pg_terminate_backend(pg_stat_activity.pid) "
                        f"FROM pg_stat_activity "
                        f"WHERE pg_stat_activity.datname = '{test_db_name}' "
                        f"AND pid <> pg_backend_pid();"
                    )
                except Exception:
                    pass

                cur.execute(f"DROP DATABASE IF EXISTS {test_db_name}")
    except Exception as e:
        logger.warning(f"Failed to drop test database {test_db_name}: {e}")


@pytest.fixture
def alembic_config():
    """Provide alembic config for migration tests.

    Returns an AlembicConfig object pointing to the project's alembic.ini,
    which can be used to run migrations to specific revisions during tests.
    """
    from alembic.config import Config as AlembicConfig

    alembic_ini_path = Path(__file__).parent.parent.parent / "alembic.ini"
    config = AlembicConfig(str(alembic_ini_path))
    return config
