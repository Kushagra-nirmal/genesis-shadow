"""
Local conversation and user-controlled personal memory services.

Hardened Transaction Architecture:
- Each conversation or memory operation and its corresponding audit entry
  are executed within the same database transaction. They succeed or fail together (atomic).
- Conversation turns query the local language model on loopback with user memories.
- Falls back to local setup instructions when the local model is offline.
- Action execution remains strictly disabled with HTTP 501.
"""

import uuid
from typing import Optional
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from models import Conversation, ConversationMessage, PersonalMemory, utc_now
from schemas import (
    ConversationCreate,
    ConversationMessageCreate,
    MemoryConflictResolutionType,
    MemoryConflictPair,
    MemoryConflictResolution,
    MemoryStatus,
    PersonalMemoryCreate,
    PersonalMemoryCorrection,
    PersonalMemorySuggestionCreate,
)
from approval_service import log_audit_event
from local_llm_client import query_local_llm, DEFAULT_FALLBACK_REPLY
import context_service
import context_assembly_service

PLACEHOLDER_REPLY = DEFAULT_FALLBACK_REPLY
MEMORY_STATUSES = {status.value for status in MemoryStatus}


def _category_value(value) -> str:
    return getattr(value, "value", value or "FACT")


def _normalized_content(value: str) -> str:
    return " ".join((value or "").casefold().split())


def _approved_conflicts(db: Session, key_entity, content: str, category=None, exclude_id=None):
    if not key_entity or not key_entity.strip():
        return []
    query = db.query(PersonalMemory).filter(
        PersonalMemory.status == "APPROVED",
        func.lower(PersonalMemory.key_entity) == key_entity.strip().casefold(),
    )
    if category is not None:
        query = query.filter(PersonalMemory.category == _category_value(category))
    if exclude_id:
        query = query.filter(PersonalMemory.id != exclude_id)
    clean_content = _normalized_content(content)
    return [row for row in query.order_by(PersonalMemory.created_at.asc(), PersonalMemory.id.asc()).all()
            if _normalized_content(row.content) != clean_content]


def _raise_conflict(conflicts):
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": "An approved memory already uses this entity with different content. Stage the candidate and resolve the conflict explicitly.",
            "conflicting_memory_ids": [row.id for row in conflicts],
        },
    )


def generate_assistant_reply(
    db: Session,
    conversation_id: str,
    user_message: str,
    store_messages: bool,
) -> str:
    """Generate locally using unified context assembly with prompt budget management."""
    assembled = context_assembly_service.assemble_context(
        db=db,
        query=user_message,
        conversation_id=conversation_id if store_messages else None,
    )

    _, reply = query_local_llm(
        prompt=user_message,
        memories=assembled.memory_contents,
        history=assembled.history_messages,
    )
    return reply or DEFAULT_FALLBACK_REPLY


def create_conversation(db: Session, data: ConversationCreate):
    """
    Creates a new conversation session.
    Atomic transaction: conversation record and its audit entry succeed or fail together.
    """
    try:
        conv_id = str(uuid.uuid4())
        row = Conversation(id=conv_id, title=data.title, store_messages=data.store_messages)
        db.add(row)
        log_audit_event(
            db=db,
            event_type="CONVERSATION_CREATED",
            actor="user",
            details={
                "conversation_id": conv_id,
                "title": row.title,
                "store_messages": row.store_messages
            },
            commit=False
        )
        db.commit()
        db.refresh(row)
        return row
    except Exception:
        db.rollback()
        raise


def list_conversations(db: Session):
    """Lists conversations ordered by creation time descending."""
    return db.query(Conversation).order_by(Conversation.created_at.desc()).all()


def add_message(db: Session, conversation_id: str, data: ConversationMessageCreate):
    """
    Processes a conversational message turn.
    Persists messages ONLY when store_messages is explicitly True.
    Atomic transaction: message records and audit entry succeed or fail together.
    """
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    reply = generate_assistant_reply(db, conversation_id, data.content, conversation.store_messages)

    if not conversation.store_messages:
        # Chat storage opt-in is False: message is not retained
        return False, reply

    try:
        db.add_all([
            ConversationMessage(id=str(uuid.uuid4()), conversation_id=conversation_id, role="user", content=data.content),
            ConversationMessage(id=str(uuid.uuid4()), conversation_id=conversation_id, role="assistant", content=reply),
        ])
        log_audit_event(
            db=db,
            event_type="CONVERSATION_MESSAGE_PERSISTED",
            actor="user",
            details={"conversation_id": conversation_id, "opted_in": True},
            commit=False
        )
        db.commit()
        return True, reply
    except Exception:
        db.rollback()
        raise


def list_messages(db: Session, conversation_id: str):
    """Retrieves chat message history. Returns empty list if opt-in was False."""
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    if not conversation.store_messages:
        return []
    return (
        db.query(ConversationMessage)
        .filter(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.created_at.asc(), ConversationMessage.id.asc())
        .all()
    )


def delete_conversation(db: Session, conversation_id: str):
    """
    Deletes conversation and cascades deletion to stored messages.
    Atomic transaction: conversation deletion and audit entry succeed or fail together.
    """
    row = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    try:
        db.delete(row)
        log_audit_event(
            db=db,
            event_type="CONVERSATION_DELETED",
            actor="user",
            details={"conversation_id": conversation_id},
            commit=False
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def save_memory(db: Session, data: PersonalMemoryCreate):
    """
    Persists personal memory ONLY when explicitly approved by user.
    Atomic transaction: memory record and its audit entry succeed or fail together.
    """
    key_entity = data.key_entity.strip() if data.key_entity and data.key_entity.strip() else None
    conflicts = _approved_conflicts(db, key_entity, data.content, data.category)
    if conflicts:
        _raise_conflict(conflicts)
    try:
        mem_id = str(uuid.uuid4())
        row = PersonalMemory(
            id=mem_id,
            content=data.content,
            category=_category_value(data.category),
            status="APPROVED",
            source_type="DIRECT_USER",
            key_entity=key_entity,
        )
        db.add(row)
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_EXPLICITLY_SAVED",
            actor="user",
            details={"memory_id": mem_id, "explicitly_approved": data.explicitly_approved},
            commit=False
        )
        db.commit()
        db.refresh(row)
        return row
    except Exception:
        db.rollback()
        raise


def stage_memory(db: Session, data: PersonalMemorySuggestionCreate):
    """Persist a user-submitted memory candidate without admitting it to LLM context."""
    try:
        row = PersonalMemory(
            id=str(uuid.uuid4()),
            content=data.content,
            category=_category_value(data.category),
            status="STAGED_FOR_APPROVAL",
            source_type="USER_SUBMITTED_SUGGESTION",
            key_entity=data.key_entity.strip() if data.key_entity and data.key_entity.strip() else None,
        )
        db.add(row)
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_STAGED_FOR_APPROVAL",
            actor="user",
            details={"memory_id": row.id},
            commit=False,
        )
        db.commit()
        db.refresh(row)
        return row
    except Exception:
        db.rollback()
        raise


def get_memory(db: Session, memory_id: str):
    row = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    return row


def list_memories(db: Session, status_filter: Optional[str] = "APPROVED", category_filter: Optional[str] = None):
    """Lists approved memories by default; lifecycle states can be requested explicitly."""
    query = db.query(PersonalMemory)
    if status_filter:
        clean_status = status_filter.strip().upper()
        if clean_status == "ALL":
            pass
        elif clean_status not in MEMORY_STATUSES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid memory status filter")
        else:
            query = query.filter(PersonalMemory.status == clean_status)
    if category_filter:
        query = query.filter(PersonalMemory.category == category_filter.strip().upper())
    return query.order_by(PersonalMemory.created_at.desc(), PersonalMemory.id.asc()).all()


def approve_memory(db: Session, memory_id: str):
    row = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if row.status != "STAGED_FOR_APPROVAL":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only staged memories can be approved (current status: {row.status})")
    conflicts = _approved_conflicts(db, row.key_entity, row.content, row.category, exclude_id=row.id)
    if conflicts:
        _raise_conflict(conflicts)
    try:
        changed = db.query(PersonalMemory).filter(
            PersonalMemory.id == memory_id,
            PersonalMemory.status == "STAGED_FOR_APPROVAL",
        ).update({PersonalMemory.status: "APPROVED", PersonalMemory.updated_at: utc_now()}, synchronize_session=False)
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Memory state changed; reload before approving")
        log_audit_event(
            db=db, event_type="PERSONAL_MEMORY_APPROVED", actor="user",
            details={"memory_id": memory_id}, commit=False,
        )
        db.commit()
        db.expire_all()
        return db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def reject_memory(db: Session, memory_id: str):
    return _transition_staged_memory(db, memory_id, "REJECTED", "PERSONAL_MEMORY_REJECTED")


def _transition_staged_memory(db: Session, memory_id: str, target_status: str, event_type: str):
    row = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if row.status != "STAGED_FOR_APPROVAL":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only staged memories can transition to {target_status} (current status: {row.status})")
    try:
        changed = db.query(PersonalMemory).filter(
            PersonalMemory.id == memory_id,
            PersonalMemory.status == "STAGED_FOR_APPROVAL",
        ).update({PersonalMemory.status: target_status, PersonalMemory.updated_at: utc_now()}, synchronize_session=False)
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Memory state changed; reload before retrying")
        log_audit_event(db=db, event_type=event_type, actor="user", details={"memory_id": memory_id}, commit=False)
        db.commit()
        db.expire_all()
        return db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def archive_memory(db: Session, memory_id: str):
    row = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if row.status != "APPROVED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only approved memories can be archived (current status: {row.status})")
    try:
        changed = db.query(PersonalMemory).filter(
            PersonalMemory.id == memory_id,
            PersonalMemory.status == "APPROVED",
        ).update({PersonalMemory.status: "ARCHIVED", PersonalMemory.updated_at: utc_now()}, synchronize_session=False)
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Memory state changed; reload before archiving")
        log_audit_event(db=db, event_type="PERSONAL_MEMORY_ARCHIVED", actor="user", details={"memory_id": memory_id}, commit=False)
        db.commit()
        db.expire_all()
        return db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def correct_memory(db: Session, memory_id: str, data: PersonalMemoryCorrection):
    """Copy-on-write correction: preserve the approved original as SUPERSEDED."""
    original = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if original is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if original.status != "APPROVED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only approved memories can be corrected")
    key_entity = data.key_entity.strip() if data.key_entity and data.key_entity.strip() else original.key_entity
    category = _category_value(data.category) if data.category is not None else original.category
    conflicts = _approved_conflicts(db, key_entity, data.content, category, exclude_id=original.id)
    if conflicts:
        _raise_conflict(conflicts)

    new_id = str(uuid.uuid4())
    now = utc_now()
    try:
        changed = db.query(PersonalMemory).filter(
            PersonalMemory.id == original.id,
            PersonalMemory.status == "APPROVED",
        ).update({
            PersonalMemory.status: "SUPERSEDED",
            PersonalMemory.superseded_by_id: new_id,
            PersonalMemory.updated_at: now,
        }, synchronize_session=False)
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Memory state changed; reload before correcting")

        replacement = PersonalMemory(
            id=new_id,
            content=data.content,
            category=category,
            status="APPROVED",
            source_type="USER_CORRECTION",
            source_id=original.id,
            key_entity=key_entity,
            created_at=now,
            updated_at=now,
        )
        db.add(replacement)
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_SUPERSEDED",
            actor="user",
            details={"memory_id": original.id, "superseded_by_id": new_id},
            commit=False,
        )
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_CORRECTION_APPROVED",
            actor="user",
            details={"memory_id": new_id, "source_id": original.id},
            commit=False,
        )
        db.commit()
        db.expire_all()
        return db.query(PersonalMemory).filter(PersonalMemory.id == new_id).first()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def list_memory_conflicts(db: Session):
    """Find staged candidates contradicting approved memories for the same entity and category."""
    rows = db.query(PersonalMemory).filter(
        PersonalMemory.status.in_(["APPROVED", "STAGED_FOR_APPROVAL"]),
        PersonalMemory.key_entity.isnot(None),
    ).order_by(PersonalMemory.key_entity.asc(), PersonalMemory.category.asc(), PersonalMemory.created_at.asc(), PersonalMemory.id.asc()).all()
    approved_by_key = {}
    staged = []
    for row in rows:
        entity = row.key_entity.strip().casefold() if row.key_entity else ""
        if not entity:
            continue
        key = (entity, row.category)
        if row.status == "APPROVED":
            approved_by_key.setdefault(key, []).append(row)
        else:
            staged.append(row)
    pairs = []
    for candidate in staged:
        key = (candidate.key_entity.strip().casefold(), candidate.category)
        for existing in approved_by_key.get(key, []):
            if _normalized_content(candidate.content) == _normalized_content(existing.content):
                continue
            pairs.append(MemoryConflictPair(
                first=existing,
                second=candidate,
                requires_resolution=True,
            ))
    return pairs

def resolve_memory_conflict(db: Session, memory_id: str, data: MemoryConflictResolution):
    candidate = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if candidate.status != "STAGED_FOR_APPROVAL":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only staged memories can have a conflict resolved")
    if data.resolution == MemoryConflictResolutionType.CANCEL:
        return _transition_staged_memory(db, memory_id, "REJECTED", "PERSONAL_MEMORY_CONFLICT_CANCELLED")

    if not data.conflicting_memory_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="conflicting_memory_id is required for REPLACE or COEXIST")
    existing = db.query(PersonalMemory).filter(PersonalMemory.id == data.conflicting_memory_id).first()
    if existing is None or existing.status != "APPROVED":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approved conflicting memory not found")
    if (not candidate.key_entity or not existing.key_entity
            or candidate.key_entity.strip().casefold() != existing.key_entity.strip().casefold()
            or candidate.category != existing.category
            or _normalized_content(candidate.content) == _normalized_content(existing.content)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The selected memories are not an active entity conflict")

    now = utc_now()
    try:
        if data.resolution == MemoryConflictResolutionType.REPLACE:
            changed_existing = db.query(PersonalMemory).filter(
                PersonalMemory.id == existing.id,
                PersonalMemory.status == "APPROVED",
            ).update({
                PersonalMemory.status: "SUPERSEDED",
                PersonalMemory.superseded_by_id: candidate.id,
                PersonalMemory.updated_at: now,
            }, synchronize_session=False)
            if changed_existing != 1:
                db.rollback()
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Conflicting memory state changed; reload before resolving")
        else:
            scope = (data.scope or "").strip()
            if not scope:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scope is required for COEXIST")
            scoped_key = f"{candidate.key_entity.strip()}:{scope}"
            if len(scoped_key) > 100:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Scoped entity key exceeds 100 characters")
            if _approved_conflicts(db, scoped_key, candidate.content, candidate.category, exclude_id=candidate.id):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The requested coexistence scope already has a conflicting approved memory")
            candidate.key_entity = scoped_key

        changed_candidate = db.query(PersonalMemory).filter(
            PersonalMemory.id == candidate.id,
            PersonalMemory.status == "STAGED_FOR_APPROVAL",
        ).update({PersonalMemory.status: "APPROVED", PersonalMemory.updated_at: now}, synchronize_session=False)
        if changed_candidate != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Candidate memory state changed; reload before resolving")

        if data.resolution == MemoryConflictResolutionType.REPLACE:
            log_audit_event(
                db=db,
                event_type="PERSONAL_MEMORY_SUPERSEDED",
                actor="user",
                details={"memory_id": existing.id, "replacement_memory_id": candidate.id},
                commit=False,
            )
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_CONFLICT_RESOLVED",
            actor="user",
            details={
                "memory_id": candidate.id,
                "conflicting_memory_id": existing.id,
                "resolution": data.resolution.value,
            },
            commit=False,
        )
        log_audit_event(
            db=db, event_type="PERSONAL_MEMORY_APPROVED", actor="user",
            details={"memory_id": candidate.id}, commit=False,
        )
        db.commit()
        db.expire_all()
        return db.query(PersonalMemory).filter(PersonalMemory.id == candidate.id).first()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise


def delete_memory(db: Session, memory_id: str):
    """
    Deletes a personal memory.
    Atomic transaction: memory deletion and audit entry succeed or fail together.
    """
    row = db.query(PersonalMemory).filter(PersonalMemory.id == memory_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    try:
        db.delete(row)
        log_audit_event(
            db=db,
            event_type="PERSONAL_MEMORY_DELETED",
            actor="user",
            details={"memory_id": memory_id},
            commit=False
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
