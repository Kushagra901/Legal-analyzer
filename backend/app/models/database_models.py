# database_models.py
"""
Database Models.
Defines SQLAlchemy ORM mappings for the core database schema.
"""
import json
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import CHAR, TypeDecorator

from app.core.database import Base


class VectorType(TypeDecorator):
    """
    Platform-independent Vector type for 768-dim embeddings.
    Uses pgvector's Vector in PostgreSQL, and Text (JSON) in SQLite.
    """
    impl = Text
    cache_ok = True

    def __init__(self, dim: int = 768, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql':
            return dialect.type_descriptor(Vector(self.dim))
        else:
            return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if dialect.name == 'postgresql':
            return value
        if isinstance(value, (list, tuple)):
            return json.dumps(value)
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        if dialect.name == 'postgresql':
            return list(value) if hasattr(value, '__iter__') and not isinstance(value, str) else value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return value
        return value


class GUID(TypeDecorator):
    """
    Platform-independent GUID type.
    Uses PostgreSQL's UUID type, otherwise uses CHAR(36) to prevent numeric conversion on SQLite.
    """
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql':
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        else:
            return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        elif dialect.name == 'postgresql':
            return value
        else:
            if not isinstance(value, uuid.UUID):
                return str(uuid.UUID(value))
            else:
                return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        else:
            if not isinstance(value, uuid.UUID):
                return uuid.UUID(value)
            else:
                return value


class Organization(Base):
    """
    SQLAlchemy model representing the organizations table.
    """
    __tablename__ = "organizations"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    name: str = Column(String(255), nullable=False)
    plan: str = Column(String(50), nullable=False, default="free")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    """
    SQLAlchemy model representing the users table.
    """
    __tablename__ = "users"

    id = Column(GUID, primary_key=True)
    org_id = Column(GUID, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True)
    email: str = Column(String(255), unique=True, nullable=False)
    role: str = Column(String(50), nullable=False, default="user")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Document(Base):
    """
    SQLAlchemy model representing the documents table.
    """
    __tablename__ = "documents"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename: str = Column(String(255), nullable=False)
    storage_path: str = Column(Text, nullable=True)
    status: str = Column(String(50), nullable=False, default="pending")
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )
    summary: str = Column(Text, nullable=True)
    error_message: str = Column(Text, nullable=True)
    safety_score: int = Column(Integer, nullable=True)
    risk_level: str = Column(String(50), nullable=True)
    parties = Column(JSON, nullable=True)
    key_dates = Column(JSON, nullable=True)
    key_terms = Column(JSON, nullable=True)
    missing_sections = Column(JSON, nullable=True)
    document_overview: str = Column(Text, nullable=True)
    plain_english_summary: str = Column(Text, nullable=True)


class AuditLog(Base):
    """
    SQLAlchemy model representing the audit_logs table.
    """
    __tablename__ = "audit_logs"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    action: str = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ExtractedText(Base):
    """
    SQLAlchemy model representing the extracted_text table.
    """
    __tablename__ = "extracted_text"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    content: str = Column(Text, nullable=False)
    method: str = Column(String(100), nullable=False)
    parsing_confidence: float = Column(Float, nullable=False, default=1.0)


class Clause(Base):
    """
    SQLAlchemy model representing the clauses table.
    """
    __tablename__ = "clauses"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    clause_type: str = Column(String(100), nullable=False)
    clause_text: str = Column(Text, nullable=False)
    embedding = Column(VectorType(768), nullable=True)
    confidence_score: float = Column(Float, nullable=True)
    category: str = Column(String(255), nullable=True)
    start_char: int | None = Column(Integer, nullable=True)
    end_char: int | None = Column(Integer, nullable=True)
    offset_confidence: str | None = Column(String(16), nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    risk_flags = relationship("RiskFlag", back_populates="clause", cascade="all, delete-orphan", lazy="selectin")
    explanations = relationship("ClauseExplanation", back_populates="clause", cascade="all, delete-orphan")


class RiskFlag(Base):
    """
    SQLAlchemy model representing the risk_flags table.
    """
    __tablename__ = "risk_flags"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    clause_id = Column(GUID, ForeignKey("clauses.id", ondelete="CASCADE"), nullable=False, index=True)
    severity: str = Column(String(50), nullable=False)
    explanation: str = Column(Text, nullable=False)

    clause = relationship("Clause", back_populates="risk_flags")


class ComplianceCheck(Base):
    """
    SQLAlchemy model representing the compliance_checks table.
    """
    __tablename__ = "compliance_checks"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_set: str = Column(String(100), nullable=False)
    result: str = Column(Text, nullable=False)


class LegalReference(Base):
    """
    SQLAlchemy model representing the legal_references table.
    """
    __tablename__ = "legal_references"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    source: str = Column(String(255), nullable=False)
    citation: str = Column(String(255), nullable=False)


class Report(Base):
    """
    SQLAlchemy model representing the reports table.
    """
    __tablename__ = "reports"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    format: str = Column(String(50), nullable=False)
    file_url: str = Column(Text, nullable=False)


class Notification(Base):
    """
    SQLAlchemy model representing the notifications table.
    """
    __tablename__ = "notifications"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type: str = Column(String(100), nullable=False)
    read: bool = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AutomationRun(Base):
    """
    SQLAlchemy model representing the automation_runs table.
    """
    __tablename__ = "automation_runs"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    workflow_name: str = Column(String(255), nullable=False)
    status: str = Column(String(100), nullable=False)
    retry_count: int = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ClauseReview(Base):
    """
    SQLAlchemy model representing the clause_reviews table.
    Tracks attorney review decisions and notes for individual clauses.
    """
    __tablename__ = "clause_reviews"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    clause_id = Column(GUID, ForeignKey("clauses.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    decision: str = Column(String(50), nullable=False, default="pending")
    note: str = Column(Text, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )


class DocumentChunk(Base):
    """
    SQLAlchemy model representing the document_chunks table.
    Stores ~800-character overlapping chunks and their 768-dim embeddings.
    """
    __tablename__ = "document_chunks"

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_text = Column(Text, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    embedding = Column(VectorType(768), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ChatMessage(Base):
    """
    SQLAlchemy model representing the chat_messages table.
    Stores document-scoped conversational Q&A messages.
    """
    __tablename__ = "chat_messages"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    conversation_id = Column(GUID, nullable=False, default=uuid.uuid4, index=True)
    role: str = Column(String(20), nullable=False)
    content: str = Column(Text, nullable=False)
    citations = Column(JSON, default=list)
    confidence: str = Column(String(10), default="MEDIUM")
    grounding_score: float | None = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeepExtraction(Base):
    """
    SQLAlchemy model representing the deep_extractions table.
    Stores structured deep extraction results for a document.
    """
    __tablename__ = "deep_extractions"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True)
    deal_terms = Column(JSON, default=dict)
    obligations = Column(JSON, default=list)
    risk_flags = Column(JSON, default=list)
    missing_protections = Column(JSON, default=list)
    redline_suggestions = Column(JSON, default=list)
    executive_summary: str = Column(Text, nullable=True)
    confidence: str = Column(String(10), default="MEDIUM")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ClauseExplanation(Base):
    """
    SQLAlchemy model representing the clause_explanations table.
    Stores source-linked plain-English clause explanations and faithfulness verdicts.
    """
    __tablename__ = "clause_explanations"

    __table_args__ = (
        UniqueConstraint("clause_id", "language", name="uq_clause_explanations_clause_language"),
    )

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    document_id = Column(GUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    clause_id = Column(GUID, ForeignKey("clauses.id", ondelete="CASCADE"), nullable=False, index=True)
    language: str = Column(String(16), nullable=False, default="en")
    explanation_text: str = Column(Text, nullable=False)
    sentences = Column(JSON, nullable=False, default=list)
    glossary = Column(JSON, nullable=False, default=list)
    faithfulness_score: float = Column(Float, nullable=False, default=0.0)
    faithfulness_status: str = Column(String(16), nullable=False, default="unverified")
    generator_tier: str = Column(String(16), nullable=False)
    judge_tier: str | None = Column(String(16), nullable=True)
    source_hash: str = Column(String(64), nullable=False, index=True)
    reading_grade_source: float | None = Column(Float, nullable=True)
    reading_grade_explained: float | None = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    clause = relationship("Clause", back_populates="explanations")
    feedback_items = relationship(
        "ExplanationFeedback",
        back_populates="explanation",
        cascade="all, delete-orphan",
    )


class ExplanationFeedback(Base):
    """
    SQLAlchemy model representing the explanation_feedback table.
    Records user clarity feedback on a generated clause explanation.
    """
    __tablename__ = "explanation_feedback"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    explanation_id = Column(
        GUID,
        ForeignKey("clause_explanations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(GUID, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    helpful: bool = Column(Boolean, nullable=False)
    comment: str | None = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    explanation = relationship("ClauseExplanation", back_populates="feedback_items")


class LLMCallLog(Base):
    """
    SQLAlchemy model representing the llm_call_logs table.
    Stores anonymized per-call LLM telemetry (never prompts or document text).
    """
    __tablename__ = "llm_call_logs"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    request_id: str | None = Column(String(128), nullable=True, index=True)
    document_id = Column(
        GUID,
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = Column(
        GUID,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    task: str = Column(String(64), nullable=False)
    tier_used: str = Column(String(32), nullable=False, index=True)
    fallback_depth: int = Column(Integer, nullable=False, default=0)
    attempted_tiers = Column(JSON, nullable=False, default=list)
    latency_ms: int = Column(Integer, nullable=False, default=0)
    input_tokens: int = Column(Integer, nullable=False, default=0)
    output_tokens: int = Column(Integer, nullable=False, default=0)
    est_cost_usd: float | None = Column(Float, nullable=True)
    success: bool = Column(Boolean, nullable=False, default=True)
    error_type: str | None = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

