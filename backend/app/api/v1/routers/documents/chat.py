"""
Chat router for document Q&A.
Handles vector similarity retrieval, grounded Gemini Q&A, and chat message history.
"""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.auth import get_accessible_document, get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.limiter import is_internal_service_request, limiter
from app.models import (
    AuditLog,
    ChatMessage,
    DocumentChunk,
    ExtractedText,
    User,
)
from app.models.schemas import (
    ChatCitationResponse,
    ChatHistoryItemResponse,
    ChatRequest,
    ChatResponse,
    SourceChunkResponse,
)
from app.services.chat_service import ChatService
from app.services.embedding_service import EmbeddingService
from app.services.llm_telemetry import telemetry_context

logger = logging.getLogger(__name__)

router = APIRouter()



@router.post("/{document_id}/chat", response_model=ChatResponse)
@limiter.limit("10/minute", exempt_when=is_internal_service_request)
def chat_with_document(
    request: Request,
    document_id: str,
    body: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ChatResponse:
    """
    Chat with a document using 768-dim vector similarity search over document_chunks
    and grounded Gemini Q&A.
    """
    doc = get_accessible_document(db, document_id, current_user)

    question = body.question or body.query
    if not question or not question.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question cannot be empty.")

    conv_id = uuid.uuid4()
    if body.conversation_id is not None and str(body.conversation_id).strip():
        try:
            conv_id = uuid.UUID(str(body.conversation_id).strip())
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid conversation_id format. Expected a valid UUID.",
            )

    embedding_service = EmbeddingService()

    # 1. Ensure document has chunks; if not yet chunked, chunk it now
    chunk_count = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).count()
    if chunk_count == 0:
        extracted_text_obj = db.query(ExtractedText).filter(ExtractedText.document_id == doc.id).first()
        extracted_text = extracted_text_obj.content if extracted_text_obj else ""
        if extracted_text:
            embedding_service.chunk_and_embed_document(doc.id, extracted_text, db)

    # 2. Retrieve relevant chunks strictly scoped to THIS document (top 5)
    chat_service = ChatService()
    retrieved_chunks = chat_service.retrieve_chunks(
        db=db,
        document_id=doc.id,
        query=question,
        k=5,
        embedding_service=embedding_service,
    )

    source_chunks_resp = [
        SourceChunkResponse(
            chunk_id=rc.chunk_id,
            chunk_index=rc.chunk_index,
            chunk_text=rc.chunk_text,
            similarity=round(rc.score, 4) if rc.score is not None else None,
        )
        for rc in retrieved_chunks
    ]

    chunks_data = [
        {"chunk_id": rc.chunk_id, "chunk_index": rc.chunk_index, "chunk_text": rc.chunk_text}
        for rc in retrieved_chunks
    ]

    # 3. Grounded Q&A via LLM using the retrieved chunks
    with telemetry_context(
        task="chat",
        document_id=doc.id,
        user_id=current_user.id,
        db_bind=db.get_bind(),
        reset_chain=True,
    ):
        answer_data = chat_service.answer_question_with_chunks(
            question=question,
            chunks=chunks_data,
            document_metadata={"filename": doc.filename, "document_id": str(doc.id)},
        )

    if settings.CITATION_VERIFY_ENABLED and "grounding_score" not in answer_data:
        answer_data = chat_service.verify_answer_citations(answer_data, chunks_data, generator_tier="unknown")

    stored_citations = (
        answer_data.get("_stored_citations", answer_data.get("citations", []))
        if settings.CITATION_VERIFY_ENABLED
        else answer_data.get("citations", [])
    )
    grounding_score = answer_data.get("grounding_score") if settings.CITATION_VERIFY_ENABLED else None

    # 4. Save both user question and assistant answer to chat_messages
    user_msg = ChatMessage(
        id=uuid.uuid4(),
        document_id=doc.id,
        user_id=current_user.id,
        conversation_id=conv_id,
        role="user",
        content=question
    )
    db.add(user_msg)

    assistant_msg = ChatMessage(
        id=uuid.uuid4(),
        document_id=doc.id,
        user_id=current_user.id,
        conversation_id=conv_id,
        role="assistant",
        content=answer_data.get("answer", ""),
        citations=stored_citations,
        confidence=answer_data.get("confidence", "MEDIUM"),
        grounding_score=grounding_score,
    )
    db.add(assistant_msg)

    audit_log = AuditLog(
        document_id=doc.id,
        action=f"Vector chat query executed for document: {doc.filename}"
    )
    db.add(audit_log)
    db.commit()

    logger.info("Executed vector chat query for document %s", doc.id)

    citations_resp = []
    if answer_data.get("citations"):
        for c in answer_data["citations"]:
            if c.get("dropped"):
                continue
            citations_resp.append(ChatCitationResponse(
                clause_id=c.get("clause_id"),
                clause_type=c.get("clause_type", "Document Excerpt"),
                snippet=c.get("snippet", ""),
                section_reference=c.get("section_reference"),
                chunk_id=c.get("chunk_id") if settings.CITATION_VERIFY_ENABLED else None,
                verdict=c.get("verdict") if settings.CITATION_VERIFY_ENABLED else None,
                support_score=c.get("support_score") if settings.CITATION_VERIFY_ENABLED else None,
                dropped=False if settings.CITATION_VERIFY_ENABLED and c.get("verdict") is not None else None,
            ))

    return ChatResponse(
        answer=assistant_msg.content,
        source_chunks=source_chunks_resp,
        citations=citations_resp,
        confidence=assistant_msg.confidence,
        disclaimer=answer_data.get("disclaimer", "This AI response assists document review and is not legal advice."),
        grounding_score=grounding_score,
    )


@router.get("/{document_id}/chat/history", response_model=list[ChatHistoryItemResponse])
@limiter.limit("60/minute")
def get_chat_history(
    request: Request,
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> list[ChatHistoryItemResponse]:
    """
    Retrieve chat history for a document.
    """
    doc = get_accessible_document(db, document_id, current_user)

    messages = db.query(ChatMessage).filter(ChatMessage.document_id == doc.id).order_by(ChatMessage.created_at.asc()).all()

    history = []
    for msg in messages:
        citations_resp = []
        if msg.citations:
            for c in msg.citations:
                if c.get("dropped"):
                    continue
                citations_resp.append(ChatCitationResponse(
                    clause_id=c.get("clause_id"),
                    clause_type=c.get("clause_type", ""),
                    snippet=c.get("snippet", ""),
                    section_reference=c.get("section_reference"),
                    chunk_id=c.get("chunk_id"),
                    verdict=c.get("verdict"),
                    support_score=c.get("support_score"),
                    dropped=c.get("dropped"),
                ))
        history.append(ChatHistoryItemResponse(
            id=str(msg.id),
            role=msg.role,
            content=msg.content,
            citations=citations_resp,
            confidence=msg.confidence,
            grounding_score=msg.grounding_score,
            created_at=msg.created_at.isoformat() if msg.created_at else ""
        ))

    return history
