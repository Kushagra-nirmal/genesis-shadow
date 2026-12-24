"""
Database Migrations and FTS5 Infrastructure Engine for Genesis Shadow.

Phase 3.1: Versioned, additive database migrations with SQLite FTS5 full-text indexing.

Safety Guarantees:
- Never modifies or deletes existing audit records.
- Never resets or recreates the production database.
- Idempotent: safe to run multiple times without altering existing data.
- Strict Retrieval Privacy: FTS5 synchronization triggers ONLY index memories with status = 'APPROVED'.
  Unapproved (STAGED, REJECTED, SUPERSEDED, ARCHIVED) memories are NEVER placed in the retrieval index.
- FTS5 availability is verified before any schema modification.
"""

from datetime import datetime, timezone
import logging
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("genesis.migrations")


def utc_now_iso() -> str:
    """Returns current ISO 8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def verify_fts5_support(conn: sqlite3.Connection) -> bool:
    """
    Verifies that the runtime SQLite library has FTS5 module compiled and enabled.
    Creates a temporary in-memory FTS5 table to positively confirm operational readiness.
    """
    try:
        cur = conn.cursor()
        cur.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp._verify_fts5 USING fts5(test_col)")
        cur.execute("INSERT INTO temp._verify_fts5(test_col) VALUES ('operational')")
        cur.execute("SELECT test_col FROM temp._verify_fts5 WHERE _verify_fts5 MATCH 'operational'")
        row = cur.fetchone()
        cur.execute("DROP TABLE IF EXISTS temp._verify_fts5")
        return bool(row and row[0] == "operational")
    except Exception as exc:
        logger.error(f"SQLite FTS5 verification failed: {exc}")
        return False


def get_existing_columns(conn: sqlite3.Connection, table_name: str) -> List[str]:
    """Returns a list of column names for an existing SQLite table."""
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table_name})")
    return [col[1] for col in cur.fetchall()]


def ensure_migration_tracking_table(conn: sqlite3.Connection) -> None:
    """Creates the versioned schema_migrations tracking table if not present."""
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            applied_at TEXT NOT NULL
        )
    """)
    conn.commit()


def get_applied_versions(conn: sqlite3.Connection) -> List[int]:
    """Returns list of migration versions already applied."""
    ensure_migration_tracking_table(conn)
    cur = conn.cursor()
    cur.execute("SELECT version FROM schema_migrations ORDER BY version ASC")
    return [row[0] for row in cur.fetchall()]


def apply_phase_3_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Applies Phase 3.1 Advanced Memory & FTS5 Infrastructure migration:
    1. Verifies FTS5 runtime support before executing.
    2. Additively extends `personal_memories` with lifecycle and provenance columns.
    3. Creates indexes on status, category, and key_entity.
    4. Creates `personal_memories_fts` virtual table.
    5. Establishes privacy-preserving triggers that ONLY index APPROVED memories.
    6. Synchronizes existing APPROVED memories into FTS5 index.
    7. Records migration version 2 in schema_migrations.

    Transaction Guarantee: Atomic and idempotent.
    """
    if not verify_fts5_support(conn):
        raise RuntimeError("Cannot apply Phase 3.1 migration: SQLite FTS5 module is not available in runtime.")

    ensure_migration_tracking_table(conn)
    applied = get_applied_versions(conn)

    report = {
        "migration_version": 2,
        "name": "phase_3_1_advanced_memory_fts5",
        "applied": False,
        "columns_added": [],
        "fts5_created": False,
        "triggers_created": [],
        "indexed_records_count": 0
    }

    if 2 in applied:
        report["message"] = "Migration version 2 already applied."
        return report

    existing_cols = get_existing_columns(conn, "personal_memories")

    # Additive column definitions
    new_columns = [
        ("category", "VARCHAR(30) NOT NULL DEFAULT 'FACT'"),
        ("status", "VARCHAR(20) NOT NULL DEFAULT 'APPROVED'"),
        ("source_type", "VARCHAR(30) NOT NULL DEFAULT 'DIRECT_USER'"),
        ("source_id", "VARCHAR(36) NULL"),
        ("key_entity", "VARCHAR(100) NULL"),
        ("superseded_by_id", "VARCHAR(36) NULL"),
        ("updated_at", "DATETIME NULL"),
    ]

    cur = conn.cursor()

    try:
        # 1. Additive columns
        for col_name, col_def in new_columns:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE personal_memories ADD COLUMN {col_name} {col_def}")
                report["columns_added"].append(col_name)

        # 2. Indexes
        cur.execute("CREATE INDEX IF NOT EXISTS idx_memories_status_category ON personal_memories(status, category)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_memories_key_entity ON personal_memories(key_entity)")

        # 3. Virtual table for FTS5
        cur.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS personal_memories_fts USING fts5(
                memory_id UNINDEXED,
                content,
                key_entity,
                tokenize = 'porter unicode61'
            )
        """)
        report["fts5_created"] = True

        # 4. Triggers enforcing strict privacy fence: ONLY APPROVED memories are indexed
        # Trigger on INSERT: Only index if status is APPROVED
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_personal_memories_fts_insert
            AFTER INSERT ON personal_memories
            FOR EACH ROW
            WHEN new.status = 'APPROVED'
            BEGIN
                INSERT INTO personal_memories_fts(memory_id, content, key_entity)
                VALUES (new.id, new.content, COALESCE(new.key_entity, ''));
            END;
        """)
        report["triggers_created"].append("trg_personal_memories_fts_insert")

        # Trigger on DELETE: Always clean up index
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_personal_memories_fts_delete
            AFTER DELETE ON personal_memories
            FOR EACH ROW
            BEGIN
                DELETE FROM personal_memories_fts WHERE memory_id = old.id;
            END;
        """)
        report["triggers_created"].append("trg_personal_memories_fts_delete")

        # Trigger on UPDATE: Remove old entry, re-insert ONLY if new status is APPROVED
        cur.execute("""
            CREATE TRIGGER IF NOT EXISTS trg_personal_memories_fts_update
            AFTER UPDATE ON personal_memories
            FOR EACH ROW
            BEGIN
                DELETE FROM personal_memories_fts WHERE memory_id = old.id;
                INSERT INTO personal_memories_fts(memory_id, content, key_entity)
                SELECT new.id, new.content, COALESCE(new.key_entity, '')
                WHERE new.status = 'APPROVED';
            END;
        """)
        report["triggers_created"].append("trg_personal_memories_fts_update")

        # 5. Populate FTS5 with any preexisting APPROVED memories
        cur.execute("""
            INSERT INTO personal_memories_fts(memory_id, content, key_entity)
            SELECT id, content, COALESCE(key_entity, '')
            FROM personal_memories
            WHERE status = 'APPROVED'
              AND id NOT IN (SELECT memory_id FROM personal_memories_fts)
        """)
        cur.execute("SELECT COUNT(*) FROM personal_memories_fts")
        report["indexed_records_count"] = cur.fetchone()[0]

        # 6. Record migration
        cur.execute("""
            INSERT INTO schema_migrations(version, name, applied_at)
            VALUES (2, 'phase_3_1_advanced_memory_fts5', ?)
        """, (utc_now_iso(),))

        conn.commit()
        report["applied"] = True
        return report

    except Exception:
        conn.rollback()
        raise


def rollback_phase_3_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Rolls back Phase 3.1 migration on a test or disposable database.
    Drops triggers, FTS5 virtual table, indexes, and removes version 2 from schema_migrations.
    """
    cur = conn.cursor()
    try:
        cur.execute("DROP TRIGGER IF EXISTS trg_personal_memories_fts_insert")
        cur.execute("DROP TRIGGER IF EXISTS trg_personal_memories_fts_delete")
        cur.execute("DROP TRIGGER IF EXISTS trg_personal_memories_fts_update")
        cur.execute("DROP TABLE IF EXISTS personal_memories_fts")
        cur.execute("DROP INDEX IF EXISTS idx_memories_status_category")
        cur.execute("DROP INDEX IF EXISTS idx_memories_key_entity")
        cur.execute("DELETE FROM schema_migrations WHERE version = 2")
        conn.commit()
        return {"rolled_back": True, "version": 2}
    except Exception:
        conn.rollback()
        raise


def apply_phase_4_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Applies Phase 4.1 Security Foundation & Device Trust migration:
    1. Additively extends `devices` with identity and credential metadata:
       - platform (VARCHAR(50))
       - identity_status (VARCHAR(30))
       - last_authenticated_at (DATETIME)
       - credential_version (INTEGER)
       - credential_hash (VARCHAR(128))
    2. Creates `consumed_approval_nonces` table with foreign key constraints.
    3. Backfills existing devices with platform matching device_type.
    4. Records migration version 3 in schema_migrations.

    Transaction Guarantee: Atomic and idempotent.
    """
    ensure_migration_tracking_table(conn)
    applied = get_applied_versions(conn)

    report = {
        "migration_version": 3,
        "name": "phase_4_1_security_foundation_device_trust",
        "applied": False,
        "columns_added": [],
        "table_created": False
    }

    if 3 in applied:
        report["message"] = "Migration version 3 already applied."
        return report

    existing_cols = get_existing_columns(conn, "devices")

    new_columns = [
        ("platform", "VARCHAR(50) NOT NULL DEFAULT 'windows'"),
        ("identity_status", "VARCHAR(30) NOT NULL DEFAULT 'REGISTERED'"),
        ("last_authenticated_at", "DATETIME NULL"),
        ("credential_version", "INTEGER NOT NULL DEFAULT 1"),
        ("credential_hash", "VARCHAR(128) NULL"),
    ]

    cur = conn.cursor()

    try:
        # 1. Add missing columns to devices
        for col_name, col_def in new_columns:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE devices ADD COLUMN {col_name} {col_def}")
                report["columns_added"].append(col_name)

        # 2. Backfill existing records: align platform with device_type
        if "device_type" in existing_cols:
            cur.execute("""
                UPDATE devices
                SET platform = COALESCE(device_type, 'windows')
                WHERE platform IS NULL OR platform = '' OR platform = 'windows'
            """)

        # 3. Create consumed_approval_nonces table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS consumed_approval_nonces (
                nonce VARCHAR(128) PRIMARY KEY,
                proposal_id VARCHAR(36) NOT NULL,
                device_id VARCHAR(36) NOT NULL,
                consumed_at DATETIME NOT NULL,
                FOREIGN KEY (proposal_id) REFERENCES approval_proposals(id) ON DELETE CASCADE,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_consumed_nonces_proposal ON consumed_approval_nonces(proposal_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_consumed_nonces_device ON consumed_approval_nonces(device_id)")
        report["table_created"] = True

        # 4. Record migration version 3
        cur.execute("""
            INSERT INTO schema_migrations(version, name, applied_at)
            VALUES (3, 'phase_4_1_security_foundation_device_trust', ?)
        """, (utc_now_iso(),))

        conn.commit()
        report["applied"] = True
        return report

    except Exception:
        conn.rollback()
        raise


def rollback_phase_4_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Rolls back Phase 4.1 migration on a test or disposable database.
    Drops consumed_approval_nonces table and removes version 3 from schema_migrations.
    """
    cur = conn.cursor()
    try:
        cur.execute("DROP INDEX IF EXISTS idx_consumed_nonces_proposal")
        cur.execute("DROP INDEX IF EXISTS idx_consumed_nonces_device")
        cur.execute("DROP TABLE IF EXISTS consumed_approval_nonces")
        cur.execute("DELETE FROM schema_migrations WHERE version = 3")
        conn.commit()
        return {"rolled_back": True, "version": 3}
    except Exception:
        conn.rollback()
        raise


def apply_phase_4_2_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Phase 4.2.1: Add missing action_binding_hash column to approval_proposals if not present.
    Additive schema migration; preserves existing audit log and proposals intact.
    """
    ensure_migration_tracking_table(conn)
    applied = get_applied_versions(conn)

    report: Dict[str, Any] = {
        "version": 4,
        "name": "phase_4_2_1_approval_proposals_binding_hash",
        "applied": False,
        "columns_added": []
    }

    if 4 in applied:
        report["message"] = "Migration version 4 already applied."
        return report

    existing_cols = get_existing_columns(conn, "approval_proposals")
    cur = conn.cursor()
    try:
        if "action_binding_hash" not in existing_cols:
            cur.execute("ALTER TABLE approval_proposals ADD COLUMN action_binding_hash VARCHAR(64) NOT NULL DEFAULT ''")
            report["columns_added"].append("action_binding_hash")

        cur.execute("""
            INSERT INTO schema_migrations(version, name, applied_at)
            VALUES (4, 'phase_4_2_1_approval_proposals_binding_hash', ?)
        """, (utc_now_iso(),))

        conn.commit()
        report["applied"] = True
        return report
    except Exception:
        conn.rollback()
        raise


def rollback_phase_4_2_1_migration(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Rolls back version 4 from schema_migrations."""
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM schema_migrations WHERE version = 4")
        conn.commit()
        return {"rolled_back": True, "version": 4}
    except Exception:
        conn.rollback()
        raise
