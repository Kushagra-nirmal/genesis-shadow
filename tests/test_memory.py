"""Tests for opt-in chat retention and explicitly approved memory."""
import sys
from pathlib import Path
import pytest
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
from database import Base, get_db
from main import app
import memory_service


@pytest.fixture(autouse=True)
def stub_local_model(monkeypatch):
    """Keep API tests deterministic and never contact a real model."""
    monkeypatch.setattr(
        memory_service,
        "query_local_llm",
        lambda **kwargs: (True, "Stub local answer"),
    )


def client_for(tmp_path, filename):
    engine = create_engine(f"sqlite:///{tmp_path / filename}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = override
    return TestClient(app), engine


def test_default_chat_does_not_retain_message(tmp_path):
    client, engine = client_for(tmp_path, "private.db")
    try:
        with client:
            conv = client.post("/conversations", json={}).json()
            turn = client.post(f"/conversations/{conv['id']}/messages", json={"content": "private words"})
            assert turn.status_code == 200 and turn.json()["stored"] is False
            assert client.get(f"/conversations/{conv['id']}/messages").json() == []
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_opt_in_chat_persists_and_delete_removes_history(tmp_path):
    client, engine = client_for(tmp_path, "history.db")
    try:
        with client:
            conv = client.post("/conversations", json={"store_messages": True}).json()
            turn = client.post(f"/conversations/{conv['id']}/messages", json={"content": "hello"})
            assert turn.status_code == 200 and turn.json()["stored"] is True
            messages = client.get(f"/conversations/{conv['id']}/messages").json()
            assert [m["role"] for m in messages] == ["user", "assistant"]
            assert messages[0]["content"] == "hello"
            assert client.delete(f"/conversations/{conv['id']}").status_code == 204
            assert client.get(f"/conversations/{conv['id']}/messages").status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_memories_require_explicit_approval_and_can_be_deleted(tmp_path):
    client, engine = client_for(tmp_path, "memory.db")
    try:
        with client:
            assert client.post("/memories", json={"content": "likes tea", "explicitly_approved": False}).status_code == 400
            assert client.get("/memories").json() == []
            created = client.post("/memories", json={"content": "likes tea", "explicitly_approved": True})
            assert created.status_code == 201
            memory = created.json()
            assert client.get("/memories").json()[0]["content"] == "likes tea"
            assert client.delete(f"/memories/{memory['id']}").status_code == 204
            assert client.get("/memories").json() == []
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_memory_suggestion_is_staged_and_hidden_from_approved_list(tmp_path):
    client, engine = client_for(tmp_path, "suggestion.db")
    try:
        with client:
            response = client.post("/memories/suggest", json={
                "content": "My project uses Python",
                "category": "PROJECT_CONTEXT",
                "key_entity": "my project",
            })
            assert response.status_code == 201
            candidate = response.json()
            assert candidate["status"] == "STAGED_FOR_APPROVAL"
            assert candidate["source_type"] == "USER_SUBMITTED_SUGGESTION"
            assert client.get("/memories").json() == []
            staged = client.get("/memories", params={"status": "STAGED_FOR_APPROVAL"}).json()
            assert [item["id"] for item in staged] == [candidate["id"]]
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_new_payloads_reject_unexpected_fields():
    with TestClient(app) as client:
        assert client.post("/conversations", json={"execute": "whoami"}).status_code == 400
        assert client.post("/memories", json={"content": "x", "explicitly_approved": True, "role": "system"}).status_code == 400


def test_blank_inputs_rejected(tmp_path):
    client, engine = client_for(tmp_path, "blank.db")
    try:
        with client:
            assert client.post("/conversations", json={"title": "   "}).status_code == 400
            conv = client.post("/conversations", json={}).json()
            assert client.post(f"/conversations/{conv['id']}/messages", json={"content": "   "}).status_code == 400
            assert client.post("/memories", json={"content": "   ", "explicitly_approved": True}).status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_conversation_and_memory_audit_logging(tmp_path):
    client, engine = client_for(tmp_path, "audit.db")
    try:
        with client:
            conv = client.post("/conversations", json={"title": "Audit Conv", "store_messages": True}).json()
            client.post(f"/conversations/{conv['id']}/messages", json={"content": "testing audit"})
            mem = client.post("/memories", json={"content": "important fact", "explicitly_approved": True}).json()

            audits = client.get("/audit").json()
            event_types = [a["event_type"] for a in audits]
            created_event = next(a for a in audits if a["event_type"] == "CONVERSATION_CREATED")
            saved_event = next(a for a in audits if a["event_type"] == "PERSONAL_MEMORY_EXPLICITLY_SAVED")
            assert created_event["details"]["conversation_id"] == conv["id"]
            assert saved_event["details"]["memory_id"] == mem["id"]
            assert "CONVERSATION_CREATED" in event_types
            assert "CONVERSATION_MESSAGE_PERSISTED" in event_types
            assert "PERSONAL_MEMORY_EXPLICITLY_SAVED" in event_types

            client.delete(f"/memories/{mem['id']}")
            client.delete(f"/conversations/{conv['id']}")

            audits_after = client.get("/audit").json()
            event_types_after = [a["event_type"] for a in audits_after]
            assert "PERSONAL_MEMORY_DELETED" in event_types_after
            assert "CONVERSATION_DELETED" in event_types_after
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_action_execution_remains_disabled_501(tmp_path):
    client, engine = client_for(tmp_path, "security.db")
    try:
        with client:
            res = client.post("/actions/execute/fake-approval-id")
            assert res.status_code == 404

            dev = client.post("/devices", json={"name": "PC", "device_type": "windows"}).json()
            prop = client.post("/actions/propose", json={
                "device_id": dev["device_id"],
                "action_type": "get_system_status"
            }).json()

            exec_res = client.post(f"/actions/execute/{prop['approval_id']}")
            assert exec_res.status_code == 501
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
