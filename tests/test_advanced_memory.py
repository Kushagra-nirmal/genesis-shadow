"""
Unit and Integration Tests for Genesis Shadow — Phase 3.2: Retrieval & Relevance Ranking.

Verifies:
1. Exact keyword matching.
2. Partial keyword matching (prefix wildcard).
3. BM25 relevance ordering (lower raw BM25 correctly normalized to higher rank).
4. Entity matching and category weighting.
5. Recency weighting (newer memories score higher under equal content relevance).
6. Approved-only retrieval.
7. Exclusion of staged and rejected memories.
8. Exclusion of superseded and archived memories.
9. Empty and malformed queries (punctuation, operators, injection attempts).
10. Duplicate and irrelevant queries.
11. Maximum result limits.
12. Context character-budget enforcement.
13. No-result behavior.
14. Deterministic score repeatability.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base
from models import PersonalMemory, utc_now
from migrations import apply_phase_3_1_migration
import context_service
from context_service import (
    search_relevant_memories,
    assemble_memory_context,
    sanitize_fts5_query,
    ScoredMemory,
    normalize_bm25_score,
    get_bm25_k,
    DEFAULT_BM25_K,
)
import memory_service
import task_service
from schemas import TaskPlanRequest


@pytest.fixture
def mem_db(tmp_path):
    """Provides an isolated disposable test database with Phase 3.1 schema and triggers."""
    db_file = tmp_path / "test_context.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

    raw = engine.raw_connection()
    try:
        sqlite_conn = raw.driver_connection if hasattr(raw, "driver_connection") else getattr(raw, "connection", raw)
        apply_phase_3_1_migration(sqlite_conn)
    finally:
        raw.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()
    yield db
    db.close()
    engine.dispose()


def _add_memory(
    db,
    content: str,
    status: str = "APPROVED",
    category: str = "FACT",
    key_entity: str = None,
    source_type: str = "DIRECT_USER",
    days_ago: float = 0.0
) -> PersonalMemory:
    """Helper to insert synthetic memories with deterministic timestamps."""
    created = utc_now() - timedelta(days=days_ago)
    mem = PersonalMemory(
        id=str(uuid.uuid4()),
        content=content,
        status=status,
        category=category,
        key_entity=key_entity,
        source_type=source_type,
        created_at=created
    )
    db.add(mem)
    db.commit()
    db.refresh(mem)
    return mem


def test_exact_keyword_matching(mem_db):
    """1. Exact keyword matching retrieves relevant approved memories."""
    _add_memory(mem_db, "User prefers Python for data analysis", category="PREFERENCE", key_entity="python")
    _add_memory(mem_db, "User works with Rust for systems programming", category="PREFERENCE", key_entity="rust")

    results = search_relevant_memories(mem_db, query="Python")
    assert len(results) == 1
    assert "Python for data analysis" in results[0].content
    assert results[0].norm_bm25 > 0.0


def test_partial_keyword_matching(mem_db):
    """2. Partial keyword matching retrieves terms via prefix expansion."""
    _add_memory(mem_db, "User uses Kubernetes for container orchestration", key_entity="kubernetes")
    _add_memory(mem_db, "User writes automation scripts in PowerShell", key_entity="powershell")

    # Prefix query "Kubern" should match "Kubernetes"
    results = search_relevant_memories(mem_db, query="Kubern")
    assert len(results) == 1
    assert "Kubernetes" in results[0].content

    # Prefix query "Power" should match "PowerShell"
    results2 = search_relevant_memories(mem_db, query="Power")
    assert len(results2) == 1
    assert "PowerShell" in results2[0].content


def test_bm25_relevance_ordering(mem_db):
    """3. BM25 ordering: higher frequency / density of query terms scores higher."""
    # mem_low mentions Docker once
    _add_memory(mem_db, "User has Docker installed on laptop", days_ago=10.0)
    # mem_high mentions Docker multiple times across content
    _add_memory(mem_db, "Docker Docker Docker configuration: Docker containers, Docker daemon, Docker compose", days_ago=10.0)

    results = search_relevant_memories(mem_db, query="Docker")
    assert len(results) == 2
    # The high-frequency document must have a stronger raw BM25 and rank first
    assert "Docker Docker Docker" in results[0].content
    assert results[0].norm_bm25 >= results[1].norm_bm25
    assert results[0].final_score > results[1].final_score


def test_entity_matching_and_category_weighting(mem_db):
    """4. Entity matching and category prioritization boost overall final score."""
    # Two memories with identical content relevance, but one matches target_entity and category
    _add_memory(mem_db, "Standard tool is VSCode", category="FACT", key_entity="editor", days_ago=5.0)
    _add_memory(mem_db, "Favorite tool is VSCode", category="PREFERENCE", key_entity="ide", days_ago=5.0)

    # Search specifically with target_entity="ide" and preferred_category="PREFERENCE"
    results = search_relevant_memories(
        mem_db,
        query="VSCode",
        target_entity="ide",
        preferred_category="PREFERENCE"
    )
    assert len(results) == 2
    assert results[0].key_entity == "ide"
    assert results[0].category == "PREFERENCE"
    assert results[0].entity_score == 1.0
    assert results[0].final_score > results[1].final_score


def test_recency_weighting(mem_db):
    """5. Recency weighting ranks newer memories higher when content relevance is identical."""
    _add_memory(mem_db, "User prefers dark mode theme", category="PREFERENCE", days_ago=90.0)
    _add_memory(mem_db, "User prefers dark mode theme", category="PREFERENCE", days_ago=1.0)

    results = search_relevant_memories(mem_db, query="dark mode theme")
    assert len(results) == 2
    # Newer memory (1 day ago) must rank higher than older memory (90 days ago)
    assert results[0].recency_score > results[1].recency_score
    assert results[0].created_at > results[1].created_at
    assert results[0].final_score > results[1].final_score


def test_approved_only_retrieval(mem_db):
    """6. Approved-only retrieval returns only memories in APPROVED status."""
    m1 = _add_memory(mem_db, "Approved memory about databases", status="APPROVED")
    results = search_relevant_memories(mem_db, query="databases")
    assert len(results) == 1
    assert results[0].status == "APPROVED"
    assert results[0].id == m1.id


def test_exclusion_of_staged_and_rejected_memories(mem_db):
    """7. Strict Privacy: STAGED_FOR_APPROVAL and REJECTED memories are NEVER retrieved."""
    _add_memory(mem_db, "Staged secret draft about finances", status="STAGED_FOR_APPROVAL")
    _add_memory(mem_db, "Rejected note about passwords", status="REJECTED")

    # Search for both terms
    assert search_relevant_memories(mem_db, query="finances") == []
    assert search_relevant_memories(mem_db, query="passwords") == []
    assert search_relevant_memories(mem_db, query="secret") == []


def test_exclusion_of_superseded_and_archived_memories(mem_db):
    """8. Lifecycle Privacy: SUPERSEDED and ARCHIVED memories are NEVER retrieved."""
    _add_memory(mem_db, "User used to prefer light mode in terminal", status="SUPERSEDED")
    _add_memory(mem_db, "User archived note on legacy svn repository", status="ARCHIVED")

    assert search_relevant_memories(mem_db, query="terminal") == []
    assert search_relevant_memories(mem_db, query="svn") == []
    assert search_relevant_memories(mem_db, query="legacy") == []


def test_empty_and_malformed_queries(mem_db):
    """9. Empty, whitespace-only, punctuation-heavy, and malformed queries are safely handled."""
    _add_memory(mem_db, "Active memory about Python unit testing")

    malformed_inputs = [
        "",
        "    ",
        "!!!???###",
        "((()))",
        "NOT OR AND",
        "\"unmatched quote",
        "C:\\Users\\test",
        "path/to/script.py",
        "DROP TABLE personal_memories;",
        "SELECT * FROM approval_audits WHERE 1=1;",
        "<script>alert('xss')</script>"
    ]

    for q in malformed_inputs:
        results = search_relevant_memories(mem_db, query=q)
        # Must return a valid list (either empty or matching clean alphanumeric tokens) and NEVER raise SQL errors
        assert isinstance(results, list)


def test_duplicate_and_irrelevant_results(mem_db):
    """10. Queries with zero matching terms return empty lists cleanly without crashing."""
    _add_memory(mem_db, "User works with Python and SQLite")

    results = search_relevant_memories(mem_db, query="astronomy astrophysics telescope")
    assert results == []


def test_maximum_result_limits(mem_db):
    """11. Result limit bounds the number of returned memories."""
    for i in range(10):
        _add_memory(mem_db, f"Memory {i} related to python programming")

    results_limit_3 = search_relevant_memories(mem_db, query="python", limit=3)
    assert len(results_limit_3) == 3

    results_limit_5 = search_relevant_memories(mem_db, query="python", limit=5)
    assert len(results_limit_5) == 5


def test_context_character_budget_enforcement(mem_db):
    """12. Context Assembler strictly enforces maximum character budget limits."""
    m1 = _add_memory(mem_db, "First short memory")
    m2 = _add_memory(mem_db, "Second very detailed and comprehensive memory explaining testing procedures")
    m3 = _add_memory(mem_db, "Third memory describing architecture")

    memories = search_relevant_memories(mem_db, query="memory", limit=10)
    assert len(memories) >= 3

    # Small budget: 100 characters max
    res_small = assemble_memory_context(memories, max_context_chars=100)
    assert res_small.character_count <= 100
    assert res_small.truncated is True
    assert len(res_small.memories) < len(memories)

    # Large budget: 2000 characters
    res_large = assemble_memory_context(memories, max_context_chars=2000)
    assert res_large.character_count <= 2000
    assert res_large.truncated is False
    assert len(res_large.memories) == len(memories)


def test_no_result_behavior(mem_db):
    """13. No-result behavior returns empty list and clean formatted context."""
    results = search_relevant_memories(mem_db, query="nonexistent keyword")
    assert results == []

    context_res = assemble_memory_context(results, max_context_chars=500)
    assert context_res.character_count == 0
    assert context_res.formatted_context == ""
    assert context_res.memories == []
    assert context_res.truncated is False


def test_deterministic_scoring_repeatability(mem_db):
    """14. Deterministic score repeatability: identical queries yield identical scores and order."""
    _add_memory(mem_db, "Primary database is SQLite", category="FACT", key_entity="database")
    _add_memory(mem_db, "User prefers SQLite for local storage", category="PREFERENCE", key_entity="database")

    first_run = search_relevant_memories(mem_db, query="SQLite local storage")
    second_run = search_relevant_memories(mem_db, query="SQLite local storage")

    assert len(first_run) == len(second_run)
    for r1, r2 in zip(first_run, second_run):
        assert r1.id == r2.id
        assert r1.final_score == r2.final_score
        assert r1.norm_bm25 == r2.norm_bm25
        assert r1.entity_score == r2.entity_score
        assert r1.recency_score == r2.recency_score


def test_conversation_context_is_relevant_and_approved_only(mem_db, monkeypatch):
    _add_memory(mem_db, "User prefers concise Python answers", category="PREFERENCE")
    _add_memory(mem_db, "User prefers verbose Python answers; staged", status="STAGED_FOR_APPROVAL", category="PREFERENCE")
    captured = {}

    def capture_query(**kwargs):
        captured.update(kwargs)
        return True, "local response"

    monkeypatch.setattr(memory_service, "query_local_llm", capture_query)
    reply = memory_service.generate_assistant_reply(
        mem_db, conversation_id="not-persisted", user_message="Use my Python answer preference", store_messages=False
    )

    assert reply == "local response"
    assert captured["memories"] == ["User prefers concise Python answers"]


def test_task_planning_context_is_relevant_and_approved_only(mem_db, monkeypatch):
    _add_memory(mem_db, "User prefers concise Python answers", category="PREFERENCE")
    _add_memory(mem_db, "User prefers verbose Python answers; staged", status="STAGED_FOR_APPROVAL", category="PREFERENCE")
    captured = {}

    def capture_query(prompt, memories=None, system_instruction=None):
        captured["prompt"] = prompt
        captured["memories"] = memories
        return True, json.dumps({
            "intent": "QUESTION",
            "summary": "Clarify the requested Python preference",
            "needs_clarification": True,
            "clarification_prompt": "Which Python preference should I apply?",
            "subtasks": [],
        })

    monkeypatch.setattr(task_service.local_llm_client, "query_local_llm", capture_query)
    task_service.create_task_plan(mem_db, TaskPlanRequest(goal="Use my Python answer preference"))

    assert captured["memories"] == ["User prefers concise Python answers"]
    assert "staged" not in captured["prompt"]


def test_approved_only_fallback_when_fts_table_is_unavailable(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy_context.db'}")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as db:
        _add_memory(db, "User prefers Python for data analysis", category="PREFERENCE")
        _add_memory(db, "User prefers Python for staged analysis", status="STAGED_FOR_APPROVAL", category="PREFERENCE")
        results = search_relevant_memories(db, query="Python preferences")
        assert len(results) == 1
        assert results[0].status == "APPROVED"
        assert "data analysis" in results[0].content
    engine.dispose()


# ==============================================================================
# Phase 3.2.1: BM25 Normalization Hardening Tests
# ==============================================================================


def test_bm25_candidate_independent_normalization():
    """1. Candidate-independent normalization: score of a candidate depends only on its own raw BM25."""
    score_isolated = normalize_bm25_score(-3.0, k=2.0)
    expected = 3.0 / (3.0 + 2.0)  # 0.60
    assert abs(score_isolated - expected) < 1e-6
    assert abs(score_isolated - 0.6) < 1e-6


def test_bm25_monotonicity():
    """2. Monotonicity: more negative raw BM25 (higher match strength) strictly increases normalized score."""
    raw_values = [-0.1, -0.5, -1.0, -2.0, -4.0, -8.0, -16.0, -32.0]
    normalized_scores = [normalize_bm25_score(r, k=2.0) for r in raw_values]

    for i in range(len(normalized_scores) - 1):
        assert normalized_scores[i] < normalized_scores[i + 1], (
            f"Monotonicity violated: raw {raw_values[i]} ({normalized_scores[i]}) "
            f"should be strictly less than raw {raw_values[i+1]} ({normalized_scores[i+1]})"
        )


def test_bm25_bounded_output():
    """3. Bounded output: normalized score must lie strictly in [0.0, 1.0) for any input."""
    extreme_inputs = [
        -1e9, -100000.0, -500.0, -10.0, -1.0, -0.01, -1e-6,
        0.0, 1e-6, 0.5, 10.0, 1000.0, 1e9
    ]
    for raw in extreme_inputs:
        score = normalize_bm25_score(raw, k=2.0)
        assert 0.0 <= score < 1.0, f"Score out of bounds for input {raw}: {score}"
        assert not (score != score)  # Not NaN
        assert score != float("inf") and score != float("-inf")


def test_bm25_identical_input_produces_identical_output():
    """4. Identical input produces bitwise identical normalized output."""
    raw = -3.14159265
    s1 = normalize_bm25_score(raw, k=2.0)
    s2 = normalize_bm25_score(raw, k=2.0)
    assert s1 == s2


def test_bm25_zero_and_invalid_values_handled_safely():
    """5. Zero, positive, missing, None, and invalid values safely produce 0.0 without errors."""
    invalid_inputs = [
        None,
        0.0,
        -0.0,
        1.5,
        100.0,
        float("nan"),
        float("inf"),
        float("-inf"),
        "invalid_string",
        [],
        {},
    ]
    for inp in invalid_inputs:
        score = normalize_bm25_score(inp, k=2.0)
        assert score == 0.0, f"Expected 0.0 for invalid input {inp}, got {score}"


def test_bm25_adding_unrelated_strong_candidate_does_not_change_existing_scores():
    """
    6. Adding an unrelated strong candidate does NOT change existing candidates' normalized scores.
    In Phase 3.2 (relative max scaling), introducing a strong candidate C with raw_bm25 = -20.0
    scaled down candidate A's normalized score from 1.0 (2.0/2.0) to 0.10 (2.0/20.0).
    In Phase 3.2.1 (candidate-independent saturation), candidate A's normalized score is strictly invariant.
    """
    raw_a = -2.0
    raw_b = -1.0
    raw_c = -20.0  # Strong outlier candidate

    # Scores computed without candidate C in the candidate set:
    score_a_without_c = normalize_bm25_score(raw_a, k=2.0)
    score_b_without_c = normalize_bm25_score(raw_b, k=2.0)

    # Scores computed with candidate C present in the candidate set:
    score_a_with_c = normalize_bm25_score(raw_a, k=2.0)
    score_b_with_c = normalize_bm25_score(raw_b, k=2.0)
    score_c = normalize_bm25_score(raw_c, k=2.0)

    # Strict IIA invariant: presence of C cannot alter A or B's scores
    assert score_a_without_c == score_a_with_c
    assert score_b_without_c == score_b_with_c
    assert score_c > score_a_with_c > score_b_with_c


def test_bm25_configurable_k_validation(monkeypatch):
    """7. Parameter k is configurable via environment variable and validates strictly positive values."""
    # Test valid env var
    monkeypatch.setenv("GENESIS_BM25_K", "4.0")
    assert get_bm25_k() == 4.0
    score_k4 = normalize_bm25_score(-4.0)  # 4 / (4 + 4) = 0.50
    assert abs(score_k4 - 0.50) < 1e-6

    # Test invalid env var falls back to default
    monkeypatch.setenv("GENESIS_BM25_K", "-1.0")
    assert get_bm25_k() == DEFAULT_BM25_K

    monkeypatch.setenv("GENESIS_BM25_K", "0.0")
    assert get_bm25_k() == DEFAULT_BM25_K

    monkeypatch.setenv("GENESIS_BM25_K", "not_a_number")
    assert get_bm25_k() == DEFAULT_BM25_K

    monkeypatch.delenv("GENESIS_BM25_K", raising=False)
    assert get_bm25_k() == DEFAULT_BM25_K


def test_existing_retrieval_behavior_remains_sensible(mem_db):
    """8. Existing multi-factor ranking and budget assembly work sensibly with hardened BM25."""
    _add_memory(mem_db, "User primary language is Python", category="PREFERENCE", key_entity="python")
    _add_memory(mem_db, "User secondary language is Rust", category="PREFERENCE", key_entity="rust")
    _add_memory(mem_db, "User writes shell scripts in PowerShell", category="FACT", key_entity="powershell")

    # Search query Python
    results = search_relevant_memories(mem_db, query="Python", limit=5)
    assert len(results) == 1
    assert "Python" in results[0].content
    assert 0.0 < results[0].norm_bm25 < 1.0
    assert 0.0 < results[0].final_score <= 1.0

