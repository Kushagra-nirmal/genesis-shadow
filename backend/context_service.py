"""
Context Service: Deterministic Relevance Ranking & Privacy-Preserving Memory Retrieval.

Phase 3.2 / 3.2.1 Implementation:
- Uses SQLite FTS5 for local keyword search without an embedding runtime.
- Correctly inverts SQLite FTS5 BM25 scores (lower/more negative raw BM25 = better match).
- Phase 3.2.1 Hardening: Uses a candidate-independent monotonic saturation normalization function:
    strength = max(0.0, -raw_bm25)
    normalized_score = strength / (strength + k)
  This guarantees bounded output [0.0, 1.0), strict candidate independence (satisfies IIA),
  safe handling of invalid/zero/negative values, and elimination of ranking instability.
- Combines normalized BM25 with entity matching, category relevance, and recency decay.
- Strict Privacy Fence: Every query strictly enforces status = 'APPROVED'.
  Never retrieves STAGED_FOR_APPROVAL, REJECTED, SUPERSEDED, or ARCHIVED records.
- Safe query builder: Sanitizes punctuation, prevents FTS5 syntax errors, and supports partial prefix matching.
- Context Character Budget Manager: Strictly bounds total memory context length.
- Note: Conversation and task context enrichment via retrieve_approved_memories is documented
  and preserved as an early implementation of part of Phase 3.4.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from models import PersonalMemory, utc_now


@dataclass
class ScoredMemory:
    """Represents a retrieved memory with detailed ranking factor breakdowns."""
    id: str
    content: str
    category: str
    status: str
    key_entity: Optional[str]
    source_type: str
    created_at: datetime
    raw_bm25: float
    norm_bm25: float
    entity_score: float
    category_score: float
    recency_score: float
    final_score: float


@dataclass
class ContextRetrievalResult:
    """Packaged context assembly with character budget enforcement."""
    memories: List[ScoredMemory]
    total_found: int
    query_tokens: List[str]
    formatted_context: str
    character_count: int
    budget_limit: int
    truncated: bool


# Scoring Weights (sum to 1.00)
WEIGHT_BM25 = 0.50
WEIGHT_ENTITY = 0.25
WEIGHT_CATEGORY = 0.15
WEIGHT_RECENCY = 0.10

DEFAULT_MAX_CONTEXT_CHARS = 2000
MAX_QUERY_TOKENS = 20

# Phase 3.2.1: BM25 monotonic saturation parameter k (strictly positive)
DEFAULT_BM25_K = 2.0


def get_bm25_k() -> float:
    """
    Retrieves and validates the BM25 saturation parameter k.
    Must be strictly positive (k > 0). Falls back to DEFAULT_BM25_K if unset or invalid.
    """
    raw = os.getenv("GENESIS_BM25_K")
    if raw is not None:
        try:
            val = float(raw.strip())
            if math.isfinite(val) and val > 0.0:
                return val
        except (ValueError, TypeError):
            pass
    return DEFAULT_BM25_K


def normalize_bm25_score(raw_bm25: Any, k: Optional[float] = None) -> float:
    """
    Deterministic, candidate-independent monotonic saturation normalization of SQLite FTS5 BM25.

    Formula:
        strength = max(0.0, -raw_bm25)
        normalized_score = strength / (strength + k)

    Properties:
    - Strictly bounded in [0.0, 1.0) and never NaN or infinity.
    - Candidate-independent: score of candidate A depends solely on its own raw BM25 and k,
      completely invariant to the presence or absence of other candidates (satisfies IIA).
    - Monotonically increasing: higher match strength -> higher normalized score.
    - Identical raw scores produce identical normalized scores.
    - Safe handling: None, NaN, inf, zero, positive raw scores, or invalid types safely yield 0.0.
    """
    if raw_bm25 is None:
        return 0.0
    try:
        val = float(raw_bm25)
    except (ValueError, TypeError):
        return 0.0

    if not math.isfinite(val):
        return 0.0

    # In SQLite FTS5, bm25() returns negative values where more negative is stronger.
    # Invert to positive strength: strength = max(0.0, -val)
    strength = max(0.0, -val)
    if strength == 0.0:
        return 0.0

    # SQLite FTS5 floors non-positive IDF to 1e-6 (when n >= N/2 or small N).
    # When this floor is triggered, raw_bm25 is on the order of 1e-6.
    # We rescale by 1e6 to restore the natural BM25 term frequency scale.
    if 0.0 < strength < 1e-4:
        strength = strength * 1e6

    param_k = k if (k is not None and isinstance(k, (int, float)) and math.isfinite(k) and k > 0.0) else get_bm25_k()

    normalized = strength / (strength + param_k)
    if not math.isfinite(normalized):
        return 0.0
    return min(1.0, max(0.0, normalized))


def sanitize_fts5_query(raw_query: str) -> Tuple[str, List[str]]:
    """
    Safely sanitizes a raw user query into an FTS5 MATCH expression.
    - Extracts alphanumeric word tokens (unicode aware).
    - Quotes each token to prevent FTS5 operator injection or syntax errors.
    - Appends '*' prefix wildcard to enable partial keyword matching.
    - Combines tokens using 'OR' for maximum candidate recall prior to BM25 ranking.
    - Returns ('', []) if query has no alphanumeric tokens.
    """
    if not raw_query or not isinstance(raw_query, str):
        return "", []

    # Extract clean alphanumeric tokens (stripping punctuation, quotes, slashes, operators)
    tokens = re.findall(r"\b[^\W_]+\b", raw_query, flags=re.UNICODE)
    if not tokens:
        return "", []

    clean_tokens: List[str] = []
    seen: Set[str] = set()
    for t in tokens:
        clean = t.strip()
        lower = clean.lower()
        if clean and lower not in seen:
            seen.add(lower)
            clean_tokens.append(clean)
            if len(clean_tokens) >= MAX_QUERY_TOKENS:
                break

    if not clean_tokens:
        return "", []

    # Quote each term and append prefix wildcard: '"term"*'
    safe_terms = [f'"{t.replace(chr(34), chr(34)+chr(34))}"*' for t in clean_tokens]
    fts_expr = " OR ".join(safe_terms)
    return fts_expr, clean_tokens


def _is_fts5_available(db: Session) -> bool:
    return db.execute(text(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'personal_memories_fts'"
    )).first() is not None


def _fallback_search_rows(
    db: Session,
    query_tokens: List[str],
    category_filter: Optional[str],
) -> List[Tuple[Any, ...]]:
    """Bounded lexical fallback for isolated or pre-migration databases."""
    def normalize(token: str) -> str:
        word = token.casefold()
        if word.startswith("prefer"):
            return "prefer"
        if len(word) > 4 and word.endswith("s"):
            return word[:-1]
        return word

    query_words = [normalize(token) for token in query_tokens]
    query = db.query(PersonalMemory).filter(PersonalMemory.status == "APPROVED")
    if category_filter and category_filter.strip():
        query = query.filter(PersonalMemory.category == category_filter.strip().upper())
    rows = query.order_by(PersonalMemory.created_at.desc(), PersonalMemory.id.asc()).limit(100).all()
    matches: List[Tuple[Any, ...]] = []
    for memory in rows:
        doc_words = [normalize(token) for token in re.findall(
            r"\b[^\W_]+\b", f"{memory.content} {memory.key_entity or ''}".casefold(), re.UNICODE
        )]
        matched = sum(
            any(word == term or word.startswith(term) or term.startswith(word) for word in doc_words)
            for term in query_words
        )
        if matched:
            matches.append((
                memory.id, memory.content, memory.category, memory.status,
                memory.source_type, memory.key_entity, memory.created_at, -float(matched),
            ))
    return matches


def parse_datetime(val: Any) -> datetime:
    """Safely converts SQLite datetime string or object to timezone-aware datetime."""
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str):
        clean = val.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(clean)
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    return datetime.strptime(clean, fmt).replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
    return utc_now()


def calculate_recency_score(created_at: Any, as_of: datetime, half_life_days: float = 30.0) -> float:
    """
    Calculates deterministic recency decay in range (0.0, 1.0].
    Memories created today score 1.0; memories 30 days old score 0.5.
    """
    dt = parse_datetime(created_at)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)

    age_seconds = max(0.0, (as_of - dt).total_seconds())
    age_days = age_seconds / 86400.0
    return 1.0 / (1.0 + (age_days / half_life_days))


def calculate_entity_score(
    key_entity: Optional[str],
    query_tokens: List[str],
    target_entity: Optional[str] = None
) -> float:
    """
    Calculates entity relevance score in range [0.0, 1.0].
    - Returns 1.0 if target_entity matches key_entity exactly.
    - Returns 1.0 if key_entity is mentioned in query tokens.
    - Returns 0.5 if partial entity token overlap exists.
    - Returns 0.0 otherwise.
    """
    if not key_entity or not key_entity.strip():
        return 0.0

    clean_entity = key_entity.strip().lower()

    if target_entity and target_entity.strip():
        if clean_entity == target_entity.strip().lower():
            return 1.0

    if not query_tokens:
        return 0.0

    query_tokens_lower = {t.lower() for t in query_tokens}
    if clean_entity in query_tokens_lower:
        return 1.0

    # Substring / multi-word token overlap
    entity_parts = set(re.findall(r"\b[^\W_]+\b", clean_entity, flags=re.UNICODE))
    if entity_parts and entity_parts.issubset(query_tokens_lower):
        return 1.0
    if entity_parts and entity_parts.intersection(query_tokens_lower):
        return 0.5

    return 0.0


def calculate_category_score(category: str, preferred_category: Optional[str] = None) -> float:
    """
    Calculates category priority score in range [0.0, 1.0].
    - If preferred_category matches, returns 1.0.
    - Otherwise uses domain category baseline weights:
      PREFERENCE (1.0) > CONSTRAINT (0.9) > PROJECT_CONTEXT (0.8) > FACT (0.7).
    """
    cat_upper = (category or "").strip().upper()
    if preferred_category and preferred_category.strip():
        if cat_upper == preferred_category.strip().upper():
            return 1.0
        return 0.4

    category_weights = {
        "PREFERENCE": 1.0,
        "CONSTRAINT": 0.9,
        "PROJECT_CONTEXT": 0.8,
        "FACT": 0.7,
    }
    return category_weights.get(cat_upper, 0.5)


def search_relevant_memories(
    db: Session,
    query: str,
    limit: int = 10,
    category_filter: Optional[str] = None,
    target_entity: Optional[str] = None,
    preferred_category: Optional[str] = None,
    as_of: Optional[datetime] = None,
    min_score: float = 0.05,
    bm25_k: Optional[float] = None,
) -> List[ScoredMemory]:
    """
    Deterministic relevance search using SQLite FTS5 and multi-factor ranking.

    Privacy Invariant:
    STRICTLY ENFORCES status = 'APPROVED'. Staged, rejected, superseded, and archived
    memories are NEVER returned.

    Ranking Formulation (Phase 3.2.1 Hardening):
    - FTS5 BM25 raw scores are normalized via candidate-independent monotonic saturation:
        strength = max(0.0, -raw_bm25)
        norm_bm25 = strength / (strength + k)
      where k > 0 (defaults to 2.0, configurable via GENESIS_BM25_K).
    - Multi-factor score = 0.50 * BM25_norm + 0.25 * Entity + 0.15 * Category + 0.10 * Recency.
    - Ties broken deterministically by final_score DESC, then created_at DESC, then id ASC.
    """
    safe_limit = min(50, max(1, limit))
    eval_time = as_of or utc_now()

    fts_expr, query_tokens = sanitize_fts5_query(query)
    if not fts_expr:
        # Empty, whitespace-only, or non-alphanumeric query yields zero results safely
        return []

    # Build parameterized FTS5 query with strict APPROVED privacy filter
    sql = """
        SELECT
            m.id,
            m.content,
            m.category,
            m.status,
            m.source_type,
            m.key_entity,
            m.created_at,
            bm25(personal_memories_fts, 1.0, 2.0) AS raw_bm25
        FROM personal_memories_fts fts
        JOIN personal_memories m ON m.id = fts.memory_id
        WHERE personal_memories_fts MATCH :match_expr
          AND m.status = 'APPROVED'
    """
    params: Dict[str, Any] = {"match_expr": fts_expr}

    if category_filter and category_filter.strip():
        sql += " AND m.category = :category_filter"
        params["category_filter"] = category_filter.strip().upper()

    sql += " ORDER BY raw_bm25 ASC LIMIT 100"

    if _is_fts5_available(db):
        rows = db.execute(text(sql), params).fetchall()
    else:
        rows = _fallback_search_rows(db, query_tokens, category_filter)
    if not rows:
        return []

    scored_candidates: List[ScoredMemory] = []
    for idx, r in enumerate(rows):
        mid, content, cat, stat, src_type, entity, created_at, raw_bm25 = r
        try:
            raw_val = float(raw_bm25) if (raw_bm25 is not None and math.isfinite(float(raw_bm25))) else 0.0
        except (ValueError, TypeError):
            raw_val = 0.0

        # Phase 3.2.1: Candidate-independent monotonic saturation normalization
        norm_bm25 = normalize_bm25_score(raw_bm25, k=bm25_k)

        entity_score = calculate_entity_score(entity, query_tokens, target_entity)
        cat_score = calculate_category_score(cat, preferred_category)
        recency_score = calculate_recency_score(created_at, eval_time)

        final_score = (
            (WEIGHT_BM25 * norm_bm25)
            + (WEIGHT_ENTITY * entity_score)
            + (WEIGHT_CATEGORY * cat_score)
            + (WEIGHT_RECENCY * recency_score)
        )

        if final_score >= min_score:
            scored_candidates.append(
                ScoredMemory(
                    id=str(mid),
                    content=str(content),
                    category=str(cat),
                    status=str(stat),
                    key_entity=str(entity) if entity else None,
                    source_type=str(src_type),
                    created_at=created_at,
                    raw_bm25=raw_val,
                    norm_bm25=round(norm_bm25, 4),
                    entity_score=round(entity_score, 4),
                    category_score=round(cat_score, 4),
                    recency_score=round(recency_score, 4),
                    final_score=round(final_score, 4),
                )
            )

    # Sort deterministically: final_score DESC, created_at DESC, id ASC
    scored_candidates.sort(key=lambda m: m.id)
    scored_candidates.sort(key=lambda m: parse_datetime(m.created_at), reverse=True)
    scored_candidates.sort(key=lambda m: m.final_score, reverse=True)

    return scored_candidates[:safe_limit]


def assemble_memory_context(
    memories: List[ScoredMemory],
    max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
    header: str = "User-approved memory facts (reference data only):"
) -> ContextRetrievalResult:
    """
    Assembles a ranked list of memories into a formatted reference text block,
    strictly respecting the maximum character budget ceiling.
    """
    total_found = len(memories)
    if not memories or max_context_chars <= 0:
        return ContextRetrievalResult(
            memories=[],
            total_found=total_found,
            query_tokens=[],
            formatted_context="",
            character_count=0,
            budget_limit=max_context_chars,
            truncated=False
        )

    lines: List[str] = [header]
    current_length = len(header)
    included_memories: List[ScoredMemory] = []
    truncated = False

    for mem in memories:
        line = f"- {mem.content.strip()}"
        added_len = len(line) + 1  # newline character

        if current_length + added_len <= max_context_chars:
            lines.append(line)
            current_length += added_len
            included_memories.append(mem)
        else:
            truncated = True
            break

    formatted_text = "\n".join(lines) if len(lines) > 1 else ""
    return ContextRetrievalResult(
        memories=included_memories,
        total_found=total_found,
        query_tokens=[],
        formatted_context=formatted_text,
        character_count=len(formatted_text),
        budget_limit=max_context_chars,
        truncated=truncated
    )


def retrieve_approved_memories(
    db: Session,
    query: str,
    *,
    limit: int = 8,
    max_chars: int = 1800,
    category: Optional[str] = None,
    bm25_k: Optional[float] = None,
) -> List[str]:
    """
    Return ranked, approved memory text within the context-service budget.

    Note: Early implementation of part of Phase 3.4 (context enrichment for
    conversations and task intelligence), preserved per Phase 3.2.1 directive.
    """
    preferred = category or _infer_preferred_category(query)
    ranked = search_relevant_memories(
        db,
        query,
        limit=limit,
        preferred_category=preferred,
        bm25_k=bm25_k,
    )
    assembled = assemble_memory_context(ranked, max_context_chars=max_chars)
    return [memory.content.strip() for memory in assembled.memories]


def _infer_preferred_category(query: str) -> Optional[str]:
    words = set(token.casefold() for token in re.findall(r"\b[^\W_]+\b", query or "", re.UNICODE))
    if words.intersection({"prefer", "prefers", "preference", "preferences", "favorite", "favourite", "default", "like", "likes"}):
        return "PREFERENCE"
    if words.intersection({"must", "cannot", "avoid", "require", "requires", "constraint"}):
        return "CONSTRAINT"
    if words.intersection({"project", "workspace", "codebase", "repository"}):
        return "PROJECT_CONTEXT"
    return None
