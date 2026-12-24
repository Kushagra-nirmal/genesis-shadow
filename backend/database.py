"""
Database configuration and session management for Genesis Shadow.

Local SQLite storage is used for development prototypes.
NOTE: This is local storage for the prototype Approval Gateway,
not a production clustered or encrypted store.
"""

from pathlib import Path
import os
from sqlalchemy import create_engine, text, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker

# Default SQLite database path inside the backend directory
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "genesis.db"
DB_PATH = os.getenv("GENESIS_DB_PATH", str(DEFAULT_DB_PATH))

DATABASE_URL = f"sqlite:///{DB_PATH}"

# Connect args needed for SQLite with multi-threaded FastAPI handlers
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)


def enable_sqlite_foreign_keys(target=None):
    """
    Registers an event listener to enforce SQLite foreign key constraints
    (PRAGMA foreign_keys = ON;) on every DBAPI connection.
    Target defaults to the SQLAlchemy Engine class, covering all engines.
    """
    hook_target = target if target is not None else Engine

    @event.listens_for(hook_target, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        if type(dbapi_connection).__module__ == "sqlite3":
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()


# Enforce foreign keys across all SQLite engines globally
enable_sqlite_foreign_keys(Engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """Dependency that yields a database session and closes it on exit."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """
    Creates all database tables defined in the SQLAlchemy models,
    establishes SQLite database-level triggers to enforce append-only immutability,
    and applies versioned schema migrations (including FTS5 infrastructure).
    """
    Base.metadata.create_all(bind=engine)

    # Establish database-level triggers in SQLite to strictly prohibit UPDATE and DELETE on audit records
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_update
            BEFORE UPDATE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: UPDATE operations are strictly prohibited');
            END;
        """))
        conn.execute(text("""
            CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
            BEFORE DELETE ON approval_audits
            BEGIN
                SELECT RAISE(ABORT, 'approval_audits table is append-only: DELETE operations are strictly prohibited');
            END;
        """))
        conn.commit()

    # Apply versioned migrations and FTS5 triggers
    from migrations import apply_phase_3_1_migration, apply_phase_4_1_migration, apply_phase_4_2_1_migration
    raw_conn = engine.raw_connection()
    try:
        sqlite_conn = raw_conn.driver_connection if hasattr(raw_conn, "driver_connection") else getattr(raw_conn, "connection", raw_conn)
        apply_phase_3_1_migration(sqlite_conn)
        apply_phase_4_1_migration(sqlite_conn)
        apply_phase_4_2_1_migration(sqlite_conn)
    finally:
        raw_conn.close()
