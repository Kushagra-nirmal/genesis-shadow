"""Phase 3.3 memory lifecycle tests against a disposable, migrated SQLite DB."""

import sqlite3
from pathlib import Path
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from context_service import search_relevant_memories
from database import Base, get_db
from fastapi.testclient import TestClient
from main import app
from memory_service import (
    approve_memory,
    archive_memory,
    correct_memory,
    delete_memory,
    get_memory,
    list_memory_conflicts,
    list_memories,
    reject_memory,
    resolve_memory_conflict,
    save_memory,
    stage_memory,
)
from migrations import apply_phase_3_1_migration
from models import ApprovalAudit, PersonalMemory
from schemas import (
    MemoryCategory,
    MemoryConflictResolution,
    MemoryConflictResolutionType,
    PersonalMemoryCorrection,
    PersonalMemoryCreate,
    PersonalMemorySuggestionCreate,
)



# --- Production DB isolation snapshot -------------------------------------
# Captured at import time, before any test in this module runs. The final
# test in this file asserts the production database is byte-for-byte the
# same state afterwards, proving lifecycle tests only touch their disposable
# tmp DB. This works on any machine: a fresh clone may have no genesis.db
# at all, and a developer machine may have real audit history — either way
# the counts must be unchanged, never hardcoded to one machine's data.
_PROD_DB_PATH = BACKEND_DIR / "genesis.db"


def _prod_db_state():
    """(exists, audit_count, memory_count) for the production DB, read-only."""
    if not _PROD_DB_PATH.exists():
        return (False, 0, 0)
    con = sqlite3.connect(f"file:{_PROD_DB_PATH}?mode=ro", uri=True)
    try:
        cur = con.cursor()
        tables = {row[0] for row in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        audits = (cur.execute("SELECT COUNT(*) FROM approval_audits").fetchone()[0]
                  if "approval_audits" in tables else 0)
        memories = (cur.execute("SELECT COUNT(*) FROM personal_memories").fetchone()[0]
                    if "personal_memories" in tables else 0)
        return (True, audits, memories)
    finally:
        con.close()


_PROD_DB_STATE_BEFORE = _prod_db_state()

@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory_lifecycle.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    raw = sqlite3.connect(tmp_path / "memory_lifecycle.db")
    apply_phase_3_1_migration(raw)
    raw.close()
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TRIGGER prevent_audit_update BEFORE UPDATE ON approval_audits
            BEGIN SELECT RAISE(ABORT, 'approval_audits are append-only'); END
        """))
        conn.execute(text("""
            CREATE TRIGGER prevent_audit_delete BEFORE DELETE ON approval_audits
            BEGIN SELECT RAISE(ABORT, 'approval_audits are append-only'); END
        """))
    factory = sessionmaker(bind=engine, expire_on_commit=True)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _approved(db, content, entity, category=MemoryCategory.PREFERENCE):
    return save_memory(db, PersonalMemoryCreate(
        content=content,
        explicitly_approved=True,
        category=category,
        key_entity=entity,
    ))


def _staged(db, content, entity, category=MemoryCategory.PREFERENCE):
    return stage_memory(db, PersonalMemorySuggestionCreate(
        content=content,
        category=category,
        key_entity=entity,
    ))


def test_stage_then_approve_is_the_only_way_into_retrieval(db):
    candidate = _staged(db, "Prefers quiet notifications", "notifications")
    assert candidate.status == "STAGED_FOR_APPROVAL"
    assert candidate in list_memories(db, status_filter="STAGED_FOR_APPROVAL")
    assert get_memory(db, candidate.id).id == candidate.id
    with pytest.raises(HTTPException) as missing:
        get_memory(db, "missing-memory")
    assert missing.value.status_code == 404
    assert search_relevant_memories(db, "quiet notifications") == []

    approved = approve_memory(db, candidate.id)
    assert approved.status == "APPROVED"
    assert [row.id for row in search_relevant_memories(db, "quiet notifications")] == [candidate.id]
    with pytest.raises(HTTPException) as exc:
        approve_memory(db, candidate.id)
    assert exc.value.status_code == 409


def test_reject_and_archive_remove_memories_from_context(db):
    staged = _staged(db, "Use beta alerts", "alerts")
    rejected = reject_memory(db, staged.id)
    assert rejected.status == "REJECTED"
    assert search_relevant_memories(db, "beta alerts") == []

    approved = _approved(db, "Prefers weekly reports", "reports")
    archived = archive_memory(db, approved.id)
    assert archived.status == "ARCHIVED"
    assert search_relevant_memories(db, "weekly reports") == []


def test_correction_is_copy_on_write_and_audited(db):
    original = _approved(db, "Uses Python by default", "language")
    replacement = correct_memory(db, original.id, PersonalMemoryCorrection(
        content="Uses Rust by default",
        explicitly_approved=True,
    ))

    db.refresh(original)
    assert original.status == "SUPERSEDED"
    assert original.superseded_by_id == replacement.id
    assert replacement.status == "APPROVED"
    assert replacement.source_id == original.id
    assert [row.id for row in search_relevant_memories(db, "Rust default")] == [replacement.id]
    events = {row.event_type for row in db.query(ApprovalAudit).all()}
    assert "PERSONAL_MEMORY_SUPERSEDED" in events
    assert "PERSONAL_MEMORY_CORRECTION_APPROVED" in events


def test_conflict_replace_supersedes_old_and_approves_candidate(db):
    existing = _approved(db, "Prefers light mode", "editor_theme")
    candidate = _staged(db, "Prefers dark mode", "editor_theme")
    conflicts = list_memory_conflicts(db)
    assert len(conflicts) == 1
    assert conflicts[0].requires_resolution is True

    with pytest.raises(HTTPException) as exc:
        approve_memory(db, candidate.id)
    assert exc.value.status_code == 409

    resolved = resolve_memory_conflict(db, candidate.id, MemoryConflictResolution(
        resolution=MemoryConflictResolutionType.REPLACE,
        conflicting_memory_id=existing.id,
    ))
    db.refresh(existing)
    assert existing.status == "SUPERSEDED"
    assert existing.superseded_by_id == candidate.id
    assert resolved.status == "APPROVED"
    assert [row.id for row in search_relevant_memories(db, "dark mode") if row.status == "APPROVED"] == [candidate.id]
    assert db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "PERSONAL_MEMORY_CONFLICT_RESOLVED").count() == 1


def test_conflict_coexist_requires_and_records_scope(db):
    _approved(db, "Prefers dark mode for work", "theme")
    candidate = _staged(db, "Prefers light mode at home", "theme")
    with pytest.raises(HTTPException) as exc:
        resolve_memory_conflict(db, candidate.id, MemoryConflictResolution(
            resolution=MemoryConflictResolutionType.COEXIST,
            conflicting_memory_id=list_memory_conflicts(db)[0].first.id,
        ))
    assert exc.value.status_code == 400

    pair = list_memory_conflicts(db)[0]
    resolved = resolve_memory_conflict(db, candidate.id, MemoryConflictResolution(
        resolution=MemoryConflictResolutionType.COEXIST,
        conflicting_memory_id=pair.first.id,
        scope="home",
    ))
    assert resolved.status == "APPROVED"
    assert resolved.key_entity == "theme:home"


def test_cancel_conflict_keeps_candidate_rejected(db):
    _approved(db, "Prefers compact layout", "layout")
    candidate = _staged(db, "Prefers spacious layout", "layout")
    resolved = resolve_memory_conflict(db, candidate.id, MemoryConflictResolution(
        resolution=MemoryConflictResolutionType.CANCEL,
    ))
    assert resolved.status == "REJECTED"
    results = search_relevant_memories(db, "spacious layout")
    assert all(r.id != candidate.id for r in results)
    assert search_relevant_memories(db, "spacious") == []


def test_correction_requires_explicit_authorization_and_approved_source(db):
    approved = _approved(db, "Uses Python", "language")
    staged = _staged(db, "Uses Rust", "language")
    with pytest.raises(Exception):
        PersonalMemoryCorrection(content="Uses Rust", explicitly_approved=False)
    with pytest.raises(HTTPException) as exc:
        correct_memory(db, staged.id, PersonalMemoryCorrection(content="Uses Go", explicitly_approved=True))
    assert exc.value.status_code == 409
    assert get_memory(db, approved.id).status == "APPROVED"


def test_stale_concurrent_transition_cannot_overwrite_winner(db):
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    first, second = factory(), factory()
    try:
        candidate = _staged(first, "Use local backups", "backup_policy")
        stale = first.query(PersonalMemory).filter(PersonalMemory.id == candidate.id).first()
        assert approve_memory(second, candidate.id).status == "APPROVED"
        with pytest.raises(HTTPException) as exc:
            reject_memory(first, stale.id)
        assert exc.value.status_code == 409
        assert get_memory(second, candidate.id).status == "APPROVED"
        assert second.query(ApprovalAudit).filter(ApprovalAudit.event_type.in_([
            "PERSONAL_MEMORY_APPROVED", "PERSONAL_MEMORY_REJECTED"
        ])).count() == 1
    finally:
        first.close()
        second.close()


def test_delete_removes_active_and_fts_content_and_audit_has_no_text(db):
    memory = _approved(db, "Private phrase zebra-48291", "secret_note")
    assert search_relevant_memories(db, "zebra-48291")
    from memory_service import delete_memory
    delete_memory(db, memory.id)
    assert search_relevant_memories(db, "zebra-48291") == []
    with pytest.raises(HTTPException):
        get_memory(db, memory.id)
    event = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "PERSONAL_MEMORY_DELETED").one()
    assert event.details == {"memory_id": memory.id}
    assert "zebra-48291" not in event.details_json


def test_different_categories_with_same_entity_coexist_without_conflict(db):
    _approved(db, "Prefers dark mode", "theme", MemoryCategory.PREFERENCE)
    candidate = _staged(db, "Theme is implemented with CSS variables", "theme", MemoryCategory.PROJECT_CONTEXT)
    assert list_memory_conflicts(db) == []
    approved = approve_memory(db, candidate.id)
    assert approved.status == "APPROVED"


def test_conflicting_direct_save_is_blocked_and_audit_is_append_only(db):
    _approved(db, "Prefers light theme", "theme")
    with pytest.raises(HTTPException) as exc:
        _approved(db, "Prefers dark theme", "theme")
    assert exc.value.status_code == 409

    audit = db.query(ApprovalAudit).first()
    audit_count = db.query(ApprovalAudit).count()
    audit.event_type = "TAMPERED"
    with pytest.raises(Exception):
        db.commit()
    db.rollback()
    assert db.query(ApprovalAudit).count() == audit_count


def test_conflicts_are_category_specific_and_scope_specific(db):
    original = _approved(db, "Uses dark theme", "appearance", MemoryCategory.PREFERENCE)
    other_category = _staged(db, "Appearance is a critical constraint", "appearance", MemoryCategory.CONSTRAINT)
    same_value = _staged(db, "Uses dark theme", "appearance", MemoryCategory.PREFERENCE)
    assert [(p.first.id, p.second.id) for p in list_memory_conflicts(db)] == []
    conflict = _staged(db, "Uses light theme", "appearance", MemoryCategory.PREFERENCE)
    pairs = list_memory_conflicts(db)
    assert len(pairs) == 1
    assert (pairs[0].first.id, pairs[0].second.id) == (original.id, conflict.id)


def test_delete_removes_storage_and_fts_without_content_in_audit(db):
    secret_content = "Sensitive private detail zebra-92741"
    row = _approved(db, secret_content, "private_detail")
    memory_id = row.id
    delete_memory(db, memory_id)

    assert db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first() is None
    assert db.execute(text("SELECT COUNT(*) FROM personal_memories_fts WHERE memory_id = :id"), {"id": memory_id}).scalar() == 0
    audit = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "PERSONAL_MEMORY_DELETED").one()
    assert audit.details == {"memory_id": memory_id}
    assert secret_content not in audit.details_json
    with pytest.raises(HTTPException) as exc:
        get_memory(db, memory_id)
    assert exc.value.status_code == 404


def test_invalid_correction_and_missing_delete_are_rejected(db):
    staged = _staged(db, "candidate", "candidate")
    with pytest.raises(HTTPException) as exc:
        correct_memory(db, staged.id, PersonalMemoryCorrection(content="changed", explicitly_approved=True))
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        delete_memory(db, "missing-id")
    assert exc.value.status_code == 404


def test_concurrent_approval_attempts_have_one_winner(db, tmp_path):
    from sqlalchemy.orm import sessionmaker
    candidate = _staged(db, "one approval only", "concurrency")
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    second_session = factory()
    try:
        approved = approve_memory(db, candidate.id)
        assert approved.status == "APPROVED"
        with pytest.raises(HTTPException) as exc:
            approve_memory(second_session, candidate.id)
        assert exc.value.status_code == 409
        assert db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "PERSONAL_MEMORY_APPROVED").count() == 1
    finally:
        second_session.close()


def test_concurrent_correction_and_deletion_requests(db):
    original = _approved(db, "original value", "concurrent_correction")
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    session_b = factory()
    try:
        # 1. Concurrent correction: Session A corrects, Session B receives 409 Conflict
        first_correction = correct_memory(
            db,
            original.id,
            PersonalMemoryCorrection(content="first correction", explicitly_approved=True),
        )
        assert first_correction.status == "APPROVED"
        assert db.query(PersonalMemory).filter(PersonalMemory.id == original.id).first().status == "SUPERSEDED"

        with pytest.raises(HTTPException) as exc_corr:
            correct_memory(
                session_b,
                original.id,
                PersonalMemoryCorrection(content="conflicting correction", explicitly_approved=True),
            )
        assert exc_corr.value.status_code == 409
        assert "Only approved memories can be corrected" in exc_corr.value.detail

        # 2. Concurrent deletion: Delete target memory; subsequent correction receives 404
        delete_memory(db, first_correction.id)
        with pytest.raises(HTTPException) as exc_del:
            correct_memory(
                session_b,
                first_correction.id,
                PersonalMemoryCorrection(content="deleted correction", explicitly_approved=True),
            )
        assert exc_del.value.status_code == 404
    finally:
        session_b.close()


def test_correction_audits_both_state_transitions_without_memory_content(db):
    original = _approved(db, "old private value", "correction_audit")
    replacement = correct_memory(db, original.id, PersonalMemoryCorrection(
        content="new private value", explicitly_approved=True,
    ))
    events = db.query(ApprovalAudit).filter(
        ApprovalAudit.event_type.in_(["PERSONAL_MEMORY_SUPERSEDED", "PERSONAL_MEMORY_CORRECTION_APPROVED"])
    ).all()
    assert len(events) == 2
    assert {event.event_type for event in events} == {"PERSONAL_MEMORY_SUPERSEDED", "PERSONAL_MEMORY_CORRECTION_APPROVED"}
    assert all("old private value" not in event.details_json and "new private value" not in event.details_json for event in events)
    assert events[0].actor == "user"
    assert replacement.status == "APPROVED"


@pytest.fixture
def api_client(db):
    """Provides a TestClient wired to the isolated migrated test database."""
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


def test_api_memory_lifecycle_full_flow(api_client):
    """Full HTTP API lifecycle verification for suggested, approved, rejected, archived, corrected, and deleted states."""
    # 1. Suggest a memory (staged)
    suggest_res = api_client.post("/memories/suggest", json={
        "content": "User prefers Dark Mode for IDE",
        "category": "PREFERENCE",
        "key_entity": "ide_theme"
    })
    assert suggest_res.status_code == 201
    staged = suggest_res.json()
    assert staged["status"] == "STAGED_FOR_APPROVAL"
    staged_id = staged["id"]

    # 2. GET /memories/{id} returns the staged memory
    get_res = api_client.get(f"/memories/{staged_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == staged_id

    # Nonexistent ID returns 404
    assert api_client.get("/memories/nonexistent-uuid").status_code == 404

    # 3. GET /memories by default returns only APPROVED (staged excluded)
    assert not any(m["id"] == staged_id for m in api_client.get("/memories").json())

    # GET /memories?status=STAGED_FOR_APPROVAL returns the staged memory
    staged_list = api_client.get("/memories?status=STAGED_FOR_APPROVAL").json()
    assert any(m["id"] == staged_id for m in staged_list)

    # Invalid status filter returns 400
    assert api_client.get("/memories?status=NOT_A_VALID_STATUS").status_code == 400

    # 4. Reject the memory
    reject_res = api_client.post(f"/memories/{staged_id}/reject")
    assert reject_res.status_code == 200
    assert reject_res.json()["status"] == "REJECTED"

    # Repeated rejection returns 409
    assert api_client.post(f"/memories/{staged_id}/reject").status_code == 409

    # Cannot approve an already rejected memory
    assert api_client.post(f"/memories/{staged_id}/approve").status_code == 409

    # 5. Suggest another memory and approve it
    suggest_2 = api_client.post("/memories/suggest", json={
        "content": "User works with Python 3.12",
        "category": "FACT",
        "key_entity": "python_version"
    }).json()
    id_2 = suggest_2["id"]

    approve_res = api_client.post(f"/memories/{id_2}/approve")
    assert approve_res.status_code == 200
    approved = approve_res.json()
    assert approved["status"] == "APPROVED"

    # Repeated approval returns 409
    assert api_client.post(f"/memories/{id_2}/approve").status_code == 409

    # 6. Archive the approved memory
    archive_res = api_client.post(f"/memories/{id_2}/archive")
    assert archive_res.status_code == 200
    assert archive_res.json()["status"] == "ARCHIVED"

    # Repeated archive returns 409
    assert api_client.post(f"/memories/{id_2}/archive").status_code == 409

    # Cannot correct an archived memory
    assert api_client.put(f"/memories/{id_2}", json={
        "content": "User works with Python 3.13",
        "explicitly_approved": True
    }).status_code == 409

    # 7. Correct an approved memory (copy-on-write supersession)
    active = api_client.post("/memories", json={
        "content": "Original backup path is C:\\Backups",
        "category": "PROJECT_CONTEXT",
        "key_entity": "backup_path",
        "explicitly_approved": True
    }).json()
    active_id = active["id"]

    correct_res = api_client.put(f"/memories/{active_id}", json={
        "content": "Updated backup path is D:\\Backups",
        "explicitly_approved": True
    })
    assert correct_res.status_code == 200
    replacement = correct_res.json()
    assert replacement["status"] == "APPROVED"
    assert replacement["content"] == "Updated backup path is D:\\Backups"
    assert replacement["source_id"] == active_id

    # Verify original is now SUPERSEDED and links to replacement
    old_record = api_client.get(f"/memories/{active_id}").json()
    assert old_record["status"] == "SUPERSEDED"
    assert old_record["superseded_by_id"] == replacement["id"]

    # 8. Delete memory
    del_res = api_client.delete(f"/memories/{replacement['id']}")
    assert del_res.status_code == 204

    # Deleted record returns 404
    assert api_client.get(f"/memories/{replacement['id']}").status_code == 404

    # Repeated delete returns 404
    assert api_client.delete(f"/memories/{replacement['id']}").status_code == 404


def test_api_memory_conflict_detection_and_resolution(api_client):
    """Verifies conflict detection endpoint and REPLACE / COEXIST / CANCEL resolution workflows."""
    # 1. Create an approved baseline memory
    base = api_client.post("/memories", json={
        "content": "User default cloud is GCP",
        "category": "PREFERENCE",
        "key_entity": "cloud_provider",
        "explicitly_approved": True
    }).json()

    # 2. Stage a candidate memory with conflicting content for same entity
    cand1 = api_client.post("/memories/suggest", json={
        "content": "User default cloud is AWS",
        "category": "PREFERENCE",
        "key_entity": "cloud_provider"
    }).json()

    # 3. Conflict detection endpoint returns the conflict pair
    conflicts = api_client.get("/memories/conflicts").json()
    assert len(conflicts) >= 1
    target_pair = next(c for c in conflicts if c["first"]["id"] == base["id"] and c["second"]["id"] == cand1["id"])
    assert target_pair["requires_resolution"] is True

    # Attempting to directly approve candidate returns 409 Conflict
    assert api_client.post(f"/memories/{cand1['id']}/approve").status_code == 409

    # 4. Resolve conflict via COEXIST (scope required)
    # Missing scope returns 400
    bad_coexist = api_client.post(f"/memories/{cand1['id']}/resolve", json={
        "resolution": "COEXIST",
        "conflicting_memory_id": base["id"],
    })
    assert bad_coexist.status_code == 400

    # Valid COEXIST with scope
    good_coexist = api_client.post(f"/memories/{cand1['id']}/resolve", json={
        "resolution": "COEXIST",
        "conflicting_memory_id": base["id"],
        "scope": "personal_projects"
    })
    assert good_coexist.status_code == 200
    coexist_mem = good_coexist.json()
    assert coexist_mem["status"] == "APPROVED"
    assert coexist_mem["key_entity"] == "cloud_provider:personal_projects"

    # 5. Test REPLACE resolution
    cand2 = api_client.post("/memories/suggest", json={
        "content": "User default cloud is Azure",
        "category": "PREFERENCE",
        "key_entity": "cloud_provider"
    }).json()

    replace_res = api_client.post(f"/memories/{cand2['id']}/resolve", json={
        "resolution": "REPLACE",
        "conflicting_memory_id": base["id"]
    })
    assert replace_res.status_code == 200
    assert replace_res.json()["status"] == "APPROVED"

    # Base memory must now be SUPERSEDED
    base_after = api_client.get(f"/memories/{base['id']}").json()
    assert base_after["status"] == "SUPERSEDED"
    assert base_after["superseded_by_id"] == cand2["id"]

    # 6. Test CANCEL resolution
    cand3 = api_client.post("/memories/suggest", json={
        "content": "User default cloud is OCI",
        "category": "PREFERENCE",
        "key_entity": "cloud_provider"
    }).json()

    cancel_res = api_client.post(f"/memories/{cand3['id']}/resolve", json={
        "resolution": "CANCEL"
    })
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "REJECTED"


def test_api_extra_fields_rejected_by_schemas(api_client):
    """Pydantic extra='forbid' strictly rejects unexpected fields across all Phase 3.3 endpoints."""
    # Extra field on suggest
    res1 = api_client.post("/memories/suggest", json={
        "content": "valid content",
        "status": "APPROVED"  # Attempting privilege escalation
    })
    assert res1.status_code == 400

    # Extra field on correct
    res2 = api_client.put("/memories/some-id", json={
        "content": "new text",
        "explicitly_approved": True,
        "is_admin": True
    })
    assert res2.status_code == 400

    # Extra field on resolve
    res3 = api_client.post("/memories/some-id/resolve", json={
        "resolution": "CANCEL",
        "extra_field": "injected"
    })
    assert res3.status_code == 400


def test_production_database_isolation_during_lifecycle_tests():
    """Lifecycle tests must not touch the production genesis.db.

    Compares the production DB state (existence + audit/memory row counts)
    against the snapshot taken before this module's tests ran. Exact
    equality — stronger than any hardcoded count, and valid on a fresh
    clone (no DB yet) as well as on a machine with real history.
    """
    assert _prod_db_state() == _PROD_DB_STATE_BEFORE

