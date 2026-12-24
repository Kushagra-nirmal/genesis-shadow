"""
Tests for Hardened Audit Logging (Atomic Transactions) and Local Language Model Client.

Verifies:
1. Transaction atomicity: conversation / memory changes and their audit records succeed or fail together.
2. Local Language Model: loopback-only enforcement, external network blocking, offline fallback, and memory injection.
3. Action execution remaining strictly disabled with HTTP 501.
"""

from pathlib import Path
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base, get_db
from main import app
from models import Conversation, PersonalMemory, ApprovalAudit
from local_llm_client import (
    _local_ip,
    get_local_llm_config,
    query_local_llm,
    check_local_llm_status,
    SecurityError,
    DEFAULT_FALLBACK_REPLY
)


@pytest.fixture
def test_db(tmp_path):
    """Provides an isolated database session with audit append-only triggers."""
    db_file = tmp_path / "test_hardened.db"
    test_db_url = f"sqlite:///{db_file}"
    engine = create_engine(test_db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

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

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal, engine
    app.dependency_overrides.clear()
    engine.dispose()


# --- Part 1: Hardened Audit Logging (Atomic Transactions) ---

def test_conversation_and_audit_created_atomically(test_db):
    """Verifies conversation creation and audit log succeed together in a single transaction."""
    SessionLocal, _ = test_db
    client = TestClient(app)

    res = client.post("/conversations", json={"title": "Atomic Session", "store_messages": True})
    assert res.status_code == 201
    conv_id = res.json()["id"]

    db = SessionLocal()
    try:
        conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
        audit = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "CONVERSATION_CREATED").first()

        assert conv is not None
        assert audit is not None
        assert audit.details["conversation_id"] == conv_id
    finally:
        db.close()


def test_memory_and_audit_saved_atomically(test_db):
    """Verifies personal memory and its audit log succeed together in a single transaction."""
    SessionLocal, _ = test_db
    client = TestClient(app)

    res = client.post("/memories", json={"content": "Atomically saved memory", "explicitly_approved": True})
    assert res.status_code == 201
    mem_id = res.json()["id"]

    db = SessionLocal()
    try:
        mem = db.query(PersonalMemory).filter(PersonalMemory.id == mem_id).first()
        audit = db.query(ApprovalAudit).filter(ApprovalAudit.event_type == "PERSONAL_MEMORY_EXPLICITLY_SAVED").first()

        assert mem is not None
        assert audit is not None
        assert audit.details["memory_id"] == mem_id
    finally:
        db.close()


def test_memory_and_audit_rollback_together_on_error(test_db, monkeypatch):
    """
    Verifies that if an error occurs during commit, both the memory and audit entry roll back together.
    No orphaned memory without an audit record is left behind.
    """
    SessionLocal, _ = test_db
    db = SessionLocal()

    import memory_service
    from schemas import PersonalMemoryCreate

    # Monkeypatch db.commit on this session to simulate a database failure
    def failing_commit():
        raise RuntimeError("Simulated database failure during commit")

    monkeypatch.setattr(db, "commit", failing_commit)

    with pytest.raises(RuntimeError, match="Simulated database failure"):
        memory_service.save_memory(db, PersonalMemoryCreate(content="Uncommitted note", explicitly_approved=True))

    db.close()

    # Re-query on a clean session: verify neither memory nor audit was persisted
    fresh_db = SessionLocal()
    try:
        mems = fresh_db.query(PersonalMemory).filter(PersonalMemory.content == "Uncommitted note").all()
        audits = fresh_db.query(ApprovalAudit).filter(
            ApprovalAudit.event_type == "PERSONAL_MEMORY_EXPLICITLY_SAVED"
        ).all()
        assert len(mems) == 0
        assert len(audits) == 0
    finally:
        fresh_db.close()


# --- Part 2: Local Language Model (Loopback & Offline Security) ---

def test_loopback_host_validation():
    """Verifies that _local_ip strictly approves numeric loopback IPs and rejects external hosts."""
    # Permitted loopback IPs
    assert _local_ip("127.0.0.1").is_loopback is True
    assert _local_ip("127.0.0.2").is_loopback is True
    assert _local_ip("::1").is_loopback is True

    # Forbidden external hosts / public IPs / domain names
    with pytest.raises(SecurityError):
        _local_ip("api.openai.com")

    with pytest.raises(SecurityError):
        _local_ip("8.8.8.8")

    with pytest.raises(SecurityError):
        _local_ip("192.168.1.100")


def test_llm_config_strictly_blocks_external_hosts(monkeypatch):
    """Verifies that configuring an external LLM host raises a SecurityError."""
    monkeypatch.setenv("GENESIS_LOCAL_LLM_HOST", "api.openai.com")
    with pytest.raises(SecurityError, match="numeric loopback IP"):
        get_local_llm_config()

    monkeypatch.setenv("GENESIS_LOCAL_LLM_HOST", "8.8.8.8")
    with pytest.raises(SecurityError, match="local loopback model host"):
        get_local_llm_config()


def test_llm_status_endpoint(test_db):
    """Verifies GET /llm/status reports loopback-only and external networking disabled."""
    client = TestClient(app)
    res = client.get("/llm/status")
    assert res.status_code == 200
    data = res.json()

    assert data["loopback_only"] is True
    assert data["external_networking"] == "disabled"
    assert data["host"] in ("127.0.0.1", "::1")
    assert "501" in data["action_execution"]


def test_llm_offline_graceful_fallback(test_db, monkeypatch):
    """When the local model is offline, conversation turns return the clear offline setup explanation."""
    monkeypatch.setenv("GENESIS_LOCAL_LLM_PORT", "65534")
    client = TestClient(app)
    conv = client.post("/conversations", json={"title": "Test Fallback", "store_messages": True}).json()

    turn = client.post(f"/conversations/{conv['id']}/messages", json={"content": "What is my laptop battery?"})
    assert turn.status_code == 200
    data = turn.json()

    assert data["stored"] is True
    assert "I couldn't reach a local language model" in data["reply"]
    assert "Action execution remains disabled" in data["reply"]


def test_llm_mocked_response_with_memory_context(test_db, monkeypatch):
    """Verifies that when a local model responds, memories are injected and output is returned."""
    client = TestClient(app)
    client.post("/memories", json={"content": "User prefers concise answers", "explicitly_approved": True})
    SessionLocal, _ = test_db
    with SessionLocal() as db:
        db.add(PersonalMemory(
            id="staged-chat-memory",
            content="User prefers verbose answers; staged suggestion",
            status="STAGED_FOR_APPROVAL",
        ))
        db.commit()

    captured_prompt = {}

    def mock_query_local_llm(prompt, memories=None, history=None, system_instruction=None):
        captured_prompt["prompt"] = prompt
        captured_prompt["memories"] = memories
        return True, "Hello! Your Windows laptop is running smoothly with 12 cores."

    import memory_service
    monkeypatch.setattr(memory_service, "query_local_llm", mock_query_local_llm)

    conv = client.post("/conversations", json={"title": "Active LLM Conv", "store_messages": True}).json()
    turn = client.post(f"/conversations/{conv['id']}/messages", json={
        "content": "How should you answer considering my preference for concise responses?"
    })

    assert turn.status_code == 200
    assert turn.json()["reply"] == "Hello! Your Windows laptop is running smoothly with 12 cores."
    assert captured_prompt["prompt"] == "How should you answer considering my preference for concise responses?"
    assert captured_prompt["memories"] == ["User prefers concise answers"]


def test_action_execution_remains_501(test_db):
    """Ensures POST /actions/execute/{id} returns HTTP 501 even with conversations and LLM active."""
    client = TestClient(app)
    dev = client.post("/devices", json={"name": "PC", "device_type": "windows"}).json()
    prop = client.post("/actions/propose", json={
        "device_id": dev["device_id"],
        "action_type": "get_system_status"
    }).json()

    res = client.post(f"/actions/execute/{prop['approval_id']}")
    assert res.status_code == 501
    assert "Action execution is disabled" in res.json()["detail"]


def test_mocked_ollama_conversation_pipeline(test_db, monkeypatch):
    """
    End-to-end integration test: User -> Genesis Shadow API -> Ollama client (mocked) -> Response.
    Verifies full conversational flow without requiring a live Ollama daemon.
    """
    client = TestClient(app)
    conv = client.post("/conversations", json={"title": "Mocked Integration", "store_messages": True}).json()

    captured = []

    class FakeHTTPResponse:
        def __init__(self, data: bytes):
            self._data = data

        def read(self, *args, **kwargs):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def mock_open(request, timeout):
        captured.append(request)
        if request.full_url.endswith("/api/tags"):
            return FakeHTTPResponse(b'{"models":[{"name":"llama3.2:1b","model":"llama3.2:1b"}]}')
        return FakeHTTPResponse(b'{"message":{"content":"Mocked Ollama 1B answer for Genesis Shadow."}}')

    import local_llm_client
    monkeypatch.setattr(local_llm_client, "_open_local", mock_open)

    res = client.post(f"/conversations/{conv['id']}/messages", json={"content": "What is my system status?"})

    assert res.status_code == 200
    data = res.json()
    assert data["conversation_id"] == conv["id"]
    assert data["stored"] is True
    assert data["reply"] == "Mocked Ollama 1B answer for Genesis Shadow."

    # Verify chat history was saved in SQLite
    msgs = client.get(f"/conversations/{conv['id']}/messages").json()
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[0]["content"] == "What is my system status?"
    assert msgs[1]["role"] == "assistant"
    assert msgs[1]["content"] == "Mocked Ollama 1B answer for Genesis Shadow."

    # Verify Ollama was invoked with llama3.2:1b and stream=False
    assert len(captured) == 2
    tags_req, chat_req = captured
    assert tags_req.full_url == "http://127.0.0.1:11434/api/tags"
    assert chat_req.full_url == "http://127.0.0.1:11434/api/chat"
    import json
    chat_payload = json.loads(chat_req.data.decode("utf-8"))
    assert chat_payload["model"] == "llama3.2:1b"
    assert chat_payload["stream"] is False


def test_conversation_messages_contract_prevents_http_405(test_db):
    """
    Regression test for HTTP 405 Method Not Allowed.
    FastAPI defines DELETE on /conversations/{conversation_id}, while conversation messages
    are retrieved via GET /conversations/{conversation_id}/messages.
    Issuing GET /conversations/{conversation_id} must return 405, while
    GET /conversations/{conversation_id}/messages returns 200.
    """
    SessionLocal, _ = test_db
    client = TestClient(app)

    create_res = client.post("/conversations", json={"title": "405 Regression Verification", "store_messages": True})
    assert create_res.status_code == 201
    conv_id = create_res.json()["id"]

    # Calling GET on /conversations/{id} returns 405 Method Not Allowed
    get_conv_res = client.get(f"/conversations/{conv_id}")
    assert get_conv_res.status_code == 405

    # Correct contract: GET on /conversations/{id}/messages returns 200 OK
    get_msgs_res = client.get(f"/conversations/{conv_id}/messages")
    assert get_msgs_res.status_code == 200
    assert isinstance(get_msgs_res.json(), list)


def test_local_ollama_fallback_when_server_unavailable(monkeypatch):
    """
    Verifies that when Ollama is unreachable on loopback, query_local_llm
    fails closed to DEFAULT_FALLBACK_REPLY without leaking prompts or throwing.
    """
    monkeypatch.setenv("GENESIS_LOCAL_LLM_PORT", "19999")  # Unused port
    success, reply = query_local_llm("Hello local assistant")
    assert success is False
    assert reply == DEFAULT_FALLBACK_REPLY


def test_llm_status_schema_and_loopback_guarantee():
    """Verifies check_local_llm_status adheres to loopback-only security contract."""
    status_info = check_local_llm_status()
    assert "status" in status_info
    assert "model_available_locally" in status_info
    assert status_info["host"] == "127.0.0.1"
    assert status_info["loopback_only"] is True
    assert status_info["action_execution"] == "disabled (HTTP 501)"

