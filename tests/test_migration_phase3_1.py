"""
Test Suite for Genesis Shadow — Phase 3.1: Database Migration & FTS5 Infrastructure.

Verifies:
- FTS5 runtime support verification.
- Additive schema migration idempotency.
- Proper creation and schema of schema_migrations table.
- Extended personal_memories columns (category, status, source_type, source_id, key_entity, superseded_by_id, updated_at).
- FTS5 virtual table personal_memories_fts and indexes.
- Privacy fence: ONLY APPROVED memories are synchronized into personal_memories_fts.
  STAGED_FOR_APPROVAL, REJECTED, and SUPERSEDED memories are strictly excluded.
- Lifecycle transitions:
  * STAGED -> APPROVED causes memory to enter FTS5.
  * APPROVED -> SUPERSEDED causes memory to be purged from FTS5.
  * DELETE on personal_memories removes row from FTS5.
- Historical memory preservation: existing records remain untouched.
- Audit ledger immutability and record count preservation.
- Rollback and recovery verification on disposable database copies.
"""

from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import uuid
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Add backend to path
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base, get_db, init_db
from main import app
from models import PersonalMemory, ApprovalAudit, utc_now
from migrations import (
    apply_phase_3_1_migration,
    rollback_phase_3_1_migration,
    verify_fts5_support,
    get_applied_versions,
    get_existing_columns
)


@pytest.fixture
def disposable_migrated_db(tmp_path):
    """Provides an isolated database copy with Phase 3.1 migration applied."""
    db_file = tmp_path / "test_migrated.db"
    conn = sqlite3.connect(str(db_file))

    # Initialize baseline schema via SQLAlchemy
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

    # Add audit triggers
    with engine.connect() as eng_conn:
        eng_conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_update
            BEFORE UPDATE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: UPDATE operations are strictly prohibited');
            END;
        """))
        eng_conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
            BEFORE DELETE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: DELETE operations are strictly prohibited');
            END;
        """))
        eng_conn.commit()
    engine.dispose()

    # Apply migration 2
    res = apply_phase_3_1_migration(conn)
    yield conn, db_file
    conn.close()


def test_fts5_runtime_support():
    """Confirms that SQLite FTS5 extension is available and functional."""
    conn = sqlite3.connect(":memory:")
    assert verify_fts5_support(conn) is True
    conn.close()


def test_schema_migration_version_and_columns(disposable_migrated_db):
    """Verifies that schema_migrations records version 2 and all new columns exist."""
    conn, _ = disposable_migrated_db
    versions = get_applied_versions(conn)
    assert 2 in versions

    cols = get_existing_columns(conn, "personal_memories")
    expected_cols = [
        "id", "content", "created_at", "category", "status",
        "source_type", "source_id", "key_entity", "superseded_by_id", "updated_at"
    ]
    for c in expected_cols:
        assert c in cols, f"Expected column '{c}' in personal_memories"


def test_fts5_virtual_table_and_indexes_exist(disposable_migrated_db):
    """Verifies that personal_memories_fts and required metadata indexes are present."""
    conn, _ = disposable_migrated_db
    cur = conn.cursor()

    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='personal_memories_fts'")
    assert cur.fetchone() is not None, "personal_memories_fts virtual table missing"

    cur.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = [r[0] for r in cur.fetchall()]
    assert "idx_memories_status_category" in indexes
    assert "idx_memories_key_entity" in indexes


def test_migration_idempotency(disposable_migrated_db):
    """Verifies that applying the migration multiple times is completely idempotent and safe."""
    conn, _ = disposable_migrated_db
    res1 = apply_phase_3_1_migration(conn)
    assert res1["applied"] is False
    assert "already applied" in res1.get("message", "").lower()


def test_privacy_fence_only_approved_memories_indexed(disposable_migrated_db):
    """
    MANDATORY PRIVACY TEST:
    Verifies that unapproved memories (STAGED, REJECTED) are NEVER indexed into FTS5.
    """
    conn, _ = disposable_migrated_db
    cur = conn.cursor()

    # 1. Insert APPROVED memory
    cur.execute("""
        INSERT INTO personal_memories (id, content, category, status, source_type, key_entity, created_at)
        VALUES ('appr-1', 'User prefers dark mode in VSCode', 'PREFERENCE', 'APPROVED', 'DIRECT_USER', 'editor_theme', '2026-11-01T00:00:00Z')
    """)

    # 2. Insert STAGED memory (unapproved suggestion)
    cur.execute("""
        INSERT INTO personal_memories (id, content, category, status, source_type, key_entity, created_at)
        VALUES ('staged-1', 'User might be interested in quantum computing', 'FACT', 'STAGED_FOR_APPROVAL', 'CONVERSATION_SUGGESTION', 'interest', '2026-11-01T00:00:00Z')
    """)

    # 3. Insert REJECTED memory
    cur.execute("""
        INSERT INTO personal_memories (id, content, category, status, source_type, key_entity, created_at)
        VALUES ('rej-1', 'User rejected notifications on weekends', 'CONSTRAINT', 'REJECTED', 'CONVERSATION_SUGGESTION', 'notifications', '2026-11-01T00:00:00Z')
    """)
    conn.commit()

    # Query FTS for dark mode -> Must find appr-1
    cur.execute("SELECT memory_id, content FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("dark",))
    appr_match = cur.fetchall()
    assert len(appr_match) == 1
    assert appr_match[0][0] == "appr-1"

    # Query FTS for quantum -> Must be EMPTY (Privacy fence prevents staged memory from being indexed)
    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("quantum",))
    staged_match = cur.fetchall()
    assert len(staged_match) == 0, f"PRIVACY VIOLATION: Staged memory appeared in FTS! {staged_match}"

    # Query FTS for notifications -> Must be EMPTY (Privacy fence prevents rejected memory from being indexed)
    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("notifications",))
    rej_match = cur.fetchall()
    assert len(rej_match) == 0, f"PRIVACY VIOLATION: Rejected memory appeared in FTS! {rej_match}"


def test_fts5_lifecycle_transitions(disposable_migrated_db):
    """
    Verifies that state changes dynamically update the FTS index:
    - Approving a staged memory indexes it.
    - Superseding an approved memory purges it from the index.
    - Deleting a memory purges it from the index.
    """
    conn, _ = disposable_migrated_db
    cur = conn.cursor()

    # Step 1: Insert staged memory
    cur.execute("""
        INSERT INTO personal_memories (id, content, category, status, source_type, key_entity, created_at)
        VALUES ('st-100', 'Favorite language is Rust', 'PREFERENCE', 'STAGED_FOR_APPROVAL', 'CONVERSATION_SUGGESTION', 'language', '2026-11-01T00:00:00Z')
    """)
    conn.commit()

    # Verify not in FTS
    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("Rust",))
    assert len(cur.fetchall()) == 0

    # Step 2: User approves the memory -> status becomes APPROVED
    cur.execute("UPDATE personal_memories SET status = 'APPROVED' WHERE id = 'st-100'")
    conn.commit()

    # Verify NOW in FTS
    cur.execute("SELECT memory_id, content FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("Rust",))
    rows = cur.fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "st-100"

    # Step 3: User updates/supersedes memory -> status becomes SUPERSEDED
    cur.execute("UPDATE personal_memories SET status = 'SUPERSEDED' WHERE id = 'st-100'")
    conn.commit()

    # Verify PURGED from FTS
    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("Rust",))
    assert len(cur.fetchall()) == 0

    # Step 4: Add another approved memory and test DELETE trigger
    cur.execute("""
        INSERT INTO personal_memories (id, content, category, status, source_type, key_entity, created_at)
        VALUES ('del-1', 'Prefers monospace font JetBrains Mono', 'PREFERENCE', 'APPROVED', 'DIRECT_USER', 'font', '2026-11-01T00:00:00Z')
    """)
    conn.commit()

    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("JetBrains",))
    assert len(cur.fetchall()) == 1

    cur.execute("DELETE FROM personal_memories WHERE id = 'del-1'")
    conn.commit()

    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH ?", ("JetBrains",))
    assert len(cur.fetchall()) == 0


def test_historical_memory_and_audit_preservation(tmp_path):
    """
    Verifies that applying the migration to a database with preexisting memories
    and audit records strictly preserves all rows, IDs, and contents.
    """
    db_file = tmp_path / "test_preservation.db"
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()

    # Create original un-migrated tables
    cur.execute("""
        CREATE TABLE personal_memories (
            id VARCHAR(36) PRIMARY KEY,
            content TEXT NOT NULL,
            created_at DATETIME NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE approval_audits (
            id VARCHAR(36) PRIMARY KEY,
            event_type VARCHAR(50) NOT NULL,
            actor VARCHAR(100) NOT NULL,
            details_json TEXT NOT NULL,
            timestamp DATETIME NOT NULL
        )
    """)

    # Populate historical memories and audits
    cur.execute("INSERT INTO personal_memories VALUES ('hist-1', 'Historical memory 1', '2026-10-30T10:00:00Z')")
    cur.execute("INSERT INTO personal_memories VALUES ('hist-2', 'Historical memory 2', '2026-10-31T10:00:00Z')")
    for i in range(23):
        cur.execute(f"INSERT INTO approval_audits VALUES ('audit-{i}', 'EVENT_{i}', 'user', '{{}}', '2026-10-30T10:00:00Z')")
    conn.commit()

    # Apply migration
    res = apply_phase_3_1_migration(conn)
    assert res["applied"] is True

    # Verify audit count is EXACTLY 23
    cur.execute("SELECT COUNT(*) FROM approval_audits")
    assert cur.fetchone()[0] == 23

    # Verify historical memories are preserved with default APPROVED status
    cur.execute("SELECT id, content, status, category FROM personal_memories ORDER BY id ASC")
    mems = cur.fetchall()
    assert len(mems) == 2
    assert mems[0] == ("hist-1", "Historical memory 1", "APPROVED", "FACT")
    assert mems[1] == ("hist-2", "Historical memory 2", "APPROVED", "FACT")

    # Verify preexisting approved memories were automatically populated into FTS5
    cur.execute("SELECT memory_id FROM personal_memories_fts WHERE personal_memories_fts MATCH 'Historical'")
    assert len(cur.fetchall()) == 2
    conn.close()


def test_rollback_and_recovery(tmp_path):
    """Verifies that rollback cleanly drops triggers, virtual table, and records, allowing recovery."""
    db_file = tmp_path / "test_rollback.db"
    conn = sqlite3.connect(str(db_file))
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    engine.dispose()

    # 1. Apply
    res = apply_phase_3_1_migration(conn)
    assert res["applied"] is True

    # 2. Rollback
    roll = rollback_phase_3_1_migration(conn)
    assert roll["rolled_back"] is True

    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='personal_memories_fts'")
    assert cur.fetchone() is None
    cur.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_personal_memories_fts_%'")
    assert len(cur.fetchall()) == 0
    assert 2 not in get_applied_versions(conn)

    # 3. Re-apply (Recovery)
    recovery = apply_phase_3_1_migration(conn)
    assert recovery["applied"] is True
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='personal_memories_fts'")
    assert cur.fetchone() is not None
    conn.close()
