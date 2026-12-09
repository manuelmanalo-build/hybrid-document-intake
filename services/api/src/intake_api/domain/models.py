from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import Uuid

from intake_api.domain.enums import (
    ActorType,
    AuditEventType,
    ClaimKeyStatus,
    DispatchRequestStatus,
    DocumentStatus,
    GraphRunStatus,
    IdempotencyStatus,
    PageSegmentLabel,
    PolicyStatus,
    RegulatedCategory,
    ReviewQueue,
    SowStatus,
    UserRole,
)


class Base(DeclarativeBase):
    """Declarative base for application-owned PostgreSQL records."""


def enum_type(enum_class: type[Any], name: str, length: int) -> Enum:
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=length,
    )


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        UniqueConstraint("tenant_id", "external_subject", name="uq_users_tenant_subject"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    external_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[UserRole] = mapped_column(enum_type(UserRole, "user_role", 32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ += (ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_users_tenant"),)


class StoredObject(Base):
    __tablename__ = "stored_objects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_stored_objects_tenant_id_id"),
        UniqueConstraint("object_key", name="uq_stored_objects_object_key"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_stored_objects_tenant"),
        CheckConstraint("byte_size > 0", name="ck_stored_objects_positive_size"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    media_type: Mapped[str] = mapped_column(String(127), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_documents_tenant_id_id"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_documents_tenant"),
        ForeignKeyConstraint(
            ["tenant_id", "created_by_user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_documents_created_by_user",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "current_version_id"],
            ["document_versions.tenant_id", "document_versions.id"],
            name="fk_documents_current_version",
            use_alter=True,
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    current_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[DocumentStatus] = mapped_column(
        enum_type(DocumentStatus, "document_status", 32), nullable=False
    )
    duplicate_hash_detected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_document_versions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "document_id", "version_number", name="uq_document_versions_number"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_document_versions_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "stored_object_id"],
            ["stored_objects.tenant_id", "stored_objects.id"],
            name="fk_document_versions_stored_object",
        ),
        CheckConstraint("version_number > 0", name="ck_document_versions_positive_version"),
        CheckConstraint("byte_size > 0", name="ck_document_versions_positive_size"),
        Index("ix_document_versions_tenant_sha256", "tenant_id", "sha256"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stored_object_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    declared_media_type: Mapped[str] = mapped_column(String(127), nullable=False)
    detected_media_type: Mapped[str] = mapped_column(String(127), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DocumentStatusHistory(Base):
    __tablename__ = "document_status_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_document_status_history_document",
        ),
        Index(
            "ix_document_status_history_tenant_document_created",
            "tenant_id",
            "document_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        enum_type(DocumentStatus, "document_status_history_status", 32), nullable=False
    )
    actor_type: Mapped[ActorType] = mapped_column(
        enum_type(ActorType, "document_status_actor_type", 16), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_audit_events_tenant"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_audit_events_document",
        ),
        Index(
            "ix_audit_events_tenant_document_created",
            "tenant_id",
            "document_id",
            "created_at",
        ),
        Index("ix_audit_events_correlation", "tenant_id", "correlation_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    graph_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    agent_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_type: Mapped[AuditEventType] = mapped_column(
        enum_type(AuditEventType, "audit_event_type", 64), nullable=False
    )
    actor_type: Mapped[ActorType] = mapped_column(
        enum_type(ActorType, "audit_actor_type", 16), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    before_values: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    after_values: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    sanitized_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "operation", "key_hash", name="uq_idempotency_tenant_operation_key"
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_idempotency_tenant"),
        ForeignKeyConstraint(
            ["tenant_id", "resource_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_idempotency_document",
        ),
        CheckConstraint(
            "response_status >= 200 AND response_status < 600", name="ck_idempotency_status"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation: Mapped[str] = mapped_column(String(100), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[IdempotencyStatus] = mapped_column(
        enum_type(IdempotencyStatus, "idempotency_status", 32), nullable=False
    )
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    resource_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GraphRun(Base):
    __tablename__ = "graph_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_graph_runs_tenant_id_id"),
        UniqueConstraint("tenant_id", "document_id", name="uq_graph_runs_document"),
        UniqueConstraint("thread_id", name="uq_graph_run_thread_id"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_graph_runs_document",
        ),
        Index("ix_graph_runs_status_created", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_version: Mapped[str] = mapped_column(String(64), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[GraphRunStatus] = mapped_column(
        enum_type(GraphRunStatus, "graph_run_status", 32), nullable=False
    )
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GraphRunRequest(Base):
    __tablename__ = "graph_run_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "graph_run_id", name="uq_graph_run_requests_run"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_graph_run_requests_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_graph_run_requests_run",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_graph_run_requests_attempt_count"),
        CheckConstraint("max_attempts > 0", name="ck_graph_run_requests_max_attempts"),
        Index("ix_graph_run_requests_due", "status", "next_attempt_at"),
        Index("ix_graph_run_requests_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[DispatchRequestStatus] = mapped_column(
        enum_type(DispatchRequestStatus, "graph_dispatch_request_status", 32), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GraphResumeRequest(Base):
    __tablename__ = "graph_resume_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "graph_run_id", "resume_key", name="uq_graph_resume_key"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_graph_resume_requests_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_graph_resume_requests_run",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_graph_resume_requests_attempt_count"),
        CheckConstraint("max_attempts > 0", name="ck_graph_resume_requests_max_attempts"),
        Index("ix_graph_resume_requests_due", "status", "next_attempt_at"),
        Index("ix_graph_resume_requests_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    resume_key: Mapped[str] = mapped_column(String(128), nullable=False)
    resume_payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    status: Mapped[DispatchRequestStatus] = mapped_column(
        enum_type(DispatchRequestStatus, "graph_resume_request_status", 32), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", "version", name="uq_prompt_version"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_prompt_versions_tenant"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_agent_runs_tenant_id_id"),
        UniqueConstraint("tenant_id", "graph_run_id", name="uq_agent_runs_graph_run"),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    tool_call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extraction_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    usage_metadata: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(100))


class AgentToolCall(Base):
    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "agent_run_id", "operation_key", name="uq_agent_tool_operation"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_run_id"], ["agent_runs.tenant_id", "agent_runs.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    validated_arguments: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    result_summary: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_extraction_runs_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "agent_run_id", "operation_key", name="uq_extraction_operation"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_run_id"], ["agent_runs.tenant_id", "agent_runs.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtractionCandidate(Base):
    __tablename__ = "extraction_candidates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_extraction_candidates_tenant_id_id"),
        UniqueConstraint("tenant_id", "extraction_run_id", name="uq_candidate_extraction_run"),
        ForeignKeyConstraint(
            ["tenant_id", "extraction_run_id"], ["extraction_runs.tenant_id", "extraction_runs.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extraction_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    completeness_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtractionFieldEvidence(Base):
    __tablename__ = "extraction_field_evidence"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "candidate_id", "field_name", name="uq_candidate_field_evidence"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "candidate_id"],
            ["extraction_candidates.tenant_id", "extraction_candidates.id"],
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    candidate_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    source_page: Mapped[int | None] = mapped_column(Integer)
    evidence_excerpt: Mapped[str] = mapped_column(String(500), nullable=False)
    extraction_strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)


class AgentRecommendation(Base):
    __tablename__ = "agent_recommendations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_agent_recommendations_tenant_id_id"),
        UniqueConstraint("tenant_id", "agent_run_id", name="uq_agent_recommendations_run"),
        ForeignKeyConstraint(
            ["tenant_id", "agent_run_id"], ["agent_runs.tenant_id", "agent_runs.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extraction_candidate_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    classification_confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    recommended_disposition: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    requested_human_actions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    tools_used: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    incomplete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_suppliers_tenant_id_id"),
        UniqueConstraint("tenant_id", "tax_id", name="uq_suppliers_tax_id"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_suppliers_tenant"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    tax_id: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_purchase_orders_tenant_id_id"),
        UniqueConstraint("tenant_id", "purchase_order_number", name="uq_purchase_orders_number"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_purchase_orders_tenant"),
        ForeignKeyConstraint(["tenant_id", "supplier_id"], ["suppliers.tenant_id", "suppliers.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    supplier_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    purchase_order_number: Mapped[str] = mapped_column(String(100), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    authorized_amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ValidationRun(Base):
    __tablename__ = "validation_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_validation_runs_tenant_id_id"),
        UniqueConstraint("tenant_id", "graph_run_id", "phase", name="uq_validation_phase"),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extraction_candidate_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RuleDefinition(Base):
    __tablename__ = "rule_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_rule_definitions_tenant_id_id"),
        UniqueConstraint("tenant_id", "rule_id", "version", name="uq_rule_definition_version"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_rule_definitions_tenant"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    configuration: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ValidationResult(Base):
    __tablename__ = "validation_results"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "validation_run_id", "rule_id", name="uq_validation_result_rule"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "validation_run_id"],
            ["validation_runs.tenant_id", "validation_runs.id"],
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    validation_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(16), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(100))
    sanitized_details: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConfidenceRun(Base):
    __tablename__ = "confidence_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_confidence_runs_tenant_id_id"),
        UniqueConstraint("tenant_id", "graph_run_id", "phase", name="uq_confidence_graph_phase"),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    validation_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(64), nullable=False)
    overall_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    component_scores: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConfidenceComponent(Base):
    __tablename__ = "confidence_components"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "confidence_run_id", "component_name", name="uq_confidence_component"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "confidence_run_id"],
            ["confidence_runs.tenant_id", "confidence_runs.id"],
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    confidence_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    component_name: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    weighted_score: Mapped[Decimal | None] = mapped_column(Numeric(7, 6))
    applicable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_review_tasks_tenant_id_id"),
        UniqueConstraint("tenant_id", "graph_run_id", name="uq_review_task_graph_run"),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "claimed_by_user_id"], ["users.tenant_id", "users.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extraction_candidate_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    validation_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    confidence_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    recommendation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    claimed_by_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    response_payload: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    decision: Mapped[str | None] = mapped_column(String(32))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ReviewTaskClaim(Base):
    __tablename__ = "review_task_claims"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_review_task_claims_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "review_task_id"], ["review_tasks.tenant_id", "review_tasks.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    review_task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(64))


class ReviewedDocumentVersion(Base):
    __tablename__ = "reviewed_document_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_reviewed_versions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "review_task_id", "review_cycle", name="uq_reviewed_version_cycle"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "review_task_id"], ["review_tasks.tenant_id", "review_tasks.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "created_by_user_id"], ["users.tenant_id", "users.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    extraction_candidate_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    review_cycle: Mapped[int] = mapped_column(Integer, nullable=False)
    business_data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FieldCorrection(Base):
    __tablename__ = "field_corrections"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "reviewed_document_version_id", "field_name", name="uq_field_correction"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reviewed_document_version_id"],
            ["reviewed_document_versions.tenant_id", "reviewed_document_versions.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "corrected_by_user_id"], ["users.tenant_id", "users.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    reviewed_document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[object | None] = mapped_column(JSONB)
    new_value: Mapped[object | None] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    corrected_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "review_task_id", "review_cycle", name="uq_review_decision_cycle"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "review_task_id"], ["review_tasks.tenant_id", "review_tasks.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reviewed_document_version_id"],
            ["reviewed_document_versions.tenant_id", "reviewed_document_versions.id"],
        ),
        ForeignKeyConstraint(["tenant_id", "decided_by_user_id"], ["users.tenant_id", "users.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    review_task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewed_document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_cycle: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    decided_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WebhookOutboxEvent(Base):
    __tablename__ = "webhook_outbox_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "event_key", name="uq_webhook_outbox_event_key"),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovedBusinessRecord(Base):
    __tablename__ = "approved_business_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_approved_records_tenant_id_id"),
        UniqueConstraint("tenant_id", "document_id", name="uq_approved_record_document"),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reviewed_document_version_id"],
            ["reviewed_document_versions.tenant_id", "reviewed_document_versions.id"],
        ),
        ForeignKeyConstraint(["review_decision_id"], ["review_decisions.id"]),
        ForeignKeyConstraint(["tenant_id", "approved_by_user_id"], ["users.tenant_id", "users.id"]),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_decision_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewed_document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    business_data: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    approved_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_outbox_events_tenant_id_id"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_outbox_idempotency_key"),
        ForeignKeyConstraint(
            ["tenant_id", "approved_business_record_id"],
            ["approved_business_records.tenant_id", "approved_business_records.id"],
        ),
        ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"], ["graph_runs.tenant_id", "graph_runs.id"]
        ),
        CheckConstraint("attempt_count >= 0", name="ck_outbox_attempt_count"),
        CheckConstraint("max_attempts > 0", name="ck_outbox_max_attempts"),
        Index("ix_outbox_events_due", "status", "next_attempt_at"),
        Index("ix_outbox_events_lease", "status", "lease_expires_at"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Null for events that are not tied to an approval, such as DOCUMENT_ROUTED queue alerts.
    approved_business_record_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(100))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    callback_id: Mapped[str | None] = mapped_column(String(128))
    callback_status: Mapped[str | None] = mapped_column(String(32))
    callback_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_webhook_deliveries_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "outbox_event_id", "attempt_number", name="uq_delivery_attempt"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "outbox_event_id"], ["outbox_events.tenant_id", "outbox_events.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    outbox_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    response_summary: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeadLetterEvent(Base):
    __tablename__ = "dead_letter_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "outbox_event_id", name="uq_dead_letter_outbox"),
        ForeignKeyConstraint(
            ["tenant_id", "outbox_event_id"], ["outbox_events.tenant_id", "outbox_events.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_replayed_by_user_id"], ["users.tenant_id", "users.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    outbox_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(100), nullable=False)
    sanitized_error: Mapped[str] = mapped_column(String(500), nullable=False)
    replay_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_replayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_replayed_by_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Policy(Base):
    """Tenant-scoped personal-auto policy reference data for the claims slice (ADR 0008)."""

    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_policies_tenant_id_id"),
        UniqueConstraint("tenant_id", "policy_number", name="uq_policies_number"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_policies_tenant"),
        CheckConstraint("expiration_date > effective_date", name="ck_policies_term_order"),
        CheckConstraint(
            "(status = 'CANCELLED') = (cancellation_date IS NOT NULL)",
            name="ck_policies_cancellation_date",
        ),
        CheckConstraint(
            "collision_deductible >= 0 AND comprehensive_deductible >= 0",
            name="ck_policies_deductibles_non_negative",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    policy_number: Mapped[str] = mapped_column(String(40), nullable=False)
    named_insured: Mapped[str] = mapped_column(String(200), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiration_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[PolicyStatus] = mapped_column(
        enum_type(PolicyStatus, "policy_status", 16), nullable=False
    )
    cancellation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collision_deductible: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    comprehensive_deductible: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    liability_limits: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PolicyVehicle(Base):
    __tablename__ = "policy_vehicles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_policy_vehicles_tenant_id_id"),
        UniqueConstraint("tenant_id", "policy_id", "vin", name="uq_policy_vehicles_vin"),
        UniqueConstraint("tenant_id", "policy_id", "vehicle_seq", name="uq_policy_vehicles_seq"),
        ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["policies.tenant_id", "policies.id"],
            name="fk_policy_vehicles_policy",
        ),
        CheckConstraint("char_length(vin) = 17", name="ck_policy_vehicles_vin_length"),
        CheckConstraint("vehicle_seq >= 1", name="ck_policy_vehicles_seq_positive"),
        CheckConstraint("actual_cash_value > 0", name="ck_policy_vehicles_acv_positive"),
        Index("ix_policy_vehicles_tenant_vin", "tenant_id", "vin"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    vehicle_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    make: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    vin: Mapped[str] = mapped_column(String(17), nullable=False)
    plate: Mapped[str] = mapped_column(String(20), nullable=False)
    actual_cash_value: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentPageSegment(Base):
    """Per-page claim-packet segment labels produced by one agent run."""

    __tablename__ = "document_page_segments"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "agent_run_id", "page_number", name="uq_document_page_segment_page"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_run_id"],
            ["agent_runs.tenant_id", "agent_runs.id"],
            name="fk_document_page_segments_agent_run",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_document_page_segments_document",
        ),
        CheckConstraint(
            "page_number BETWEEN 1 AND 20", name="ck_document_page_segments_page_bound"
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_document_page_segments_confidence"
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    segment_label: Mapped[PageSegmentLabel] = mapped_column(
        enum_type(PageSegmentLabel, "page_segment_label", 32), nullable=False
    )
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimIntakeKey(Base):
    """Deterministic duplicate-detection key for CR-006, one per claim document."""

    __tablename__ = "claim_intake_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", name="uq_claim_intake_key_document"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_claim_intake_keys_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_claim_intake_keys_graph_run",
        ),
        Index(
            "ix_claim_intake_keys_lookup",
            "tenant_id",
            "policy_number",
            "vin",
            "loss_date",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    policy_number: Mapped[str] = mapped_column(String(40), nullable=False)
    vin: Mapped[str] = mapped_column(String(17), nullable=False)
    loss_date: Mapped[date] = mapped_column(Date, nullable=False)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[ClaimKeyStatus] = mapped_column(
        enum_type(ClaimKeyStatus, "claim_intake_key_status", 16), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimRoutingDecision(Base):
    """Immutable claim-routing-v1 queue assignment for one authoritative validation run.

    Kept in its own table, one row per validation run, so a revalidation after corrections adds
    a new decision instead of overwriting history. The review task uses the latest decision.
    """

    __tablename__ = "claim_routing_decisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_claim_routing_decisions_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "validation_run_id", name="uq_claim_routing_decision_validation_run"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_claim_routing_decisions_graph_run",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "validation_run_id"],
            ["validation_runs.tenant_id", "validation_runs.id"],
            name="fk_claim_routing_decisions_validation_run",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_claim_routing_decisions_document",
        ),
        Index(
            "ix_claim_routing_decisions_graph_run_created",
            "tenant_id",
            "graph_run_id",
            "created_at",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    validation_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_queue: Mapped[ReviewQueue] = mapped_column(
        enum_type(ReviewQueue, "claim_review_queue", 32), nullable=False
    )
    routing_version: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(100), nullable=False)
    flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimReroute(Base):
    """A reviewer's audited change of a claim's queue. Rules route; only people re-route."""

    __tablename__ = "claim_reroutes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_claim_reroutes_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "review_task_id"],
            ["review_tasks.tenant_id", "review_tasks.id"],
            name="fk_claim_reroutes_review_task",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "rerouted_by_user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_claim_reroutes_user",
        ),
        CheckConstraint("from_queue <> to_queue", name="ck_claim_reroutes_changes_queue"),
        CheckConstraint("char_length(reason) >= 1", name="ck_claim_reroutes_reason_present"),
        Index("ix_claim_reroutes_task_created", "tenant_id", "review_task_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    review_task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_cycle: Mapped[int] = mapped_column(Integer, nullable=False)
    from_queue: Mapped[ReviewQueue] = mapped_column(
        enum_type(ReviewQueue, "claim_reroute_from_queue", 32), nullable=False
    )
    to_queue: Mapped[ReviewQueue] = mapped_column(
        enum_type(ReviewQueue, "claim_reroute_to_queue", 32), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    rerouted_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StatementOfWork(Base):
    """Tenant-scoped agency statement of work for the brief slice (ADR 0009)."""

    __tablename__ = "statements_of_work"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_statements_of_work_tenant_id_id"),
        UniqueConstraint("tenant_id", "sow_number", name="uq_statements_of_work_number"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_statements_of_work_tenant"),
        CheckConstraint("end_date > start_date", name="ck_statements_of_work_term_order"),
        CheckConstraint(
            "total_fees >= 0 AND committed_fees >= 0 AND committed_fees <= total_fees",
            name="ck_statements_of_work_fees",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    sow_number: Mapped[str] = mapped_column(String(40), nullable=False)
    client_name: Mapped[str] = mapped_column(String(200), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[SowStatus] = mapped_column(
        enum_type(SowStatus, "sow_status", 16), nullable=False
    )
    total_fees: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    committed_fees: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    services_in_scope: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    regulated_category: Mapped[RegulatedCategory] = mapped_column(
        enum_type(RegulatedCategory, "sow_regulated_category", 16), nullable=False
    )
    account_lead: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SowBrand(Base):
    __tablename__ = "sow_brands"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sow_id", "brand", name="uq_sow_brands_brand"),
        ForeignKeyConstraint(
            ["tenant_id", "sow_id"],
            ["statements_of_work.tenant_id", "statements_of_work.id"],
            name="fk_sow_brands_sow",
        ),
        Index("ix_sow_brands_tenant_brand", "tenant_id", "brand"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    sow_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    brand: Mapped[str] = mapped_column(String(120), nullable=False)


class AssetLeadTime(Base):
    """Minimum production business days per asset type, per tenant."""

    __tablename__ = "asset_lead_times"
    __table_args__ = (
        UniqueConstraint("tenant_id", "asset_type", name="uq_asset_lead_times_type"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_asset_lead_times_tenant"),
        CheckConstraint("min_business_days >= 0", name="ck_asset_lead_times_days"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    asset_type: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    service: Mapped[str] = mapped_column(String(40), nullable=False)
    min_business_days: Mapped[int] = mapped_column(Integer, nullable=False)


class BriefIntakeKey(Base):
    """Deterministic duplicate-detection key for CB-011, one per brief document."""

    __tablename__ = "brief_intake_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", name="uq_brief_intake_key_document"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_brief_intake_keys_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_brief_intake_keys_graph_run",
        ),
        Index(
            "ix_brief_intake_keys_lookup", "tenant_id", "sow_number", "campaign_key", "launch_date"
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sow_number: Mapped[str] = mapped_column(String(40), nullable=False)
    campaign_key: Mapped[str] = mapped_column(String(200), nullable=False)
    launch_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[ClaimKeyStatus] = mapped_column(
        enum_type(ClaimKeyStatus, "brief_intake_key_status", 16), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BriefClientRequest(Base):
    """Clarifying questions a reviewer sent to the client for an incomplete brief (ADR 0009).

    The application drafts the questions from failed rules; a person edits and sends them through
    their own email, then records the final text here. The system never contacts a client.
    """

    __tablename__ = "brief_client_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_brief_client_requests_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "review_task_id"],
            ["review_tasks.tenant_id", "review_tasks.id"],
            name="fk_brief_client_requests_review_task",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "sent_by_user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_brief_client_requests_user",
        ),
        CheckConstraint("char_length(body) >= 1", name="ck_brief_client_requests_body"),
        Index("ix_brief_client_requests_task", "tenant_id", "review_task_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    review_task_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_cycle: Mapped[int] = mapped_column(Integer, nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(String(5000), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    sent_by_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DataAgreement(Base):
    """Tenant-scoped client data processing agreement for the CDP slice (ADR 0010)."""

    __tablename__ = "data_agreements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "agreement_number", name="uq_data_agreements_number"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_data_agreements_tenant"),
        CheckConstraint("end_date > start_date", name="ck_data_agreements_term_order"),
        CheckConstraint("max_retention_days > 0", name="ck_data_agreements_retention"),
        Index("ix_data_agreements_client", "tenant_id", "client_name"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    agreement_number: Mapped[str] = mapped_column(String(40), nullable=False)
    client_name: Mapped[str] = mapped_column(String(200), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[SowStatus] = mapped_column(
        enum_type(SowStatus, "data_agreement_status", 16), nullable=False
    )
    regions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    lawful_bases: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    sensitive_categories: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    max_retention_days: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CanonicalAttribute(Base):
    __tablename__ = "canonical_attributes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "attribute", name="uq_canonical_attributes_name"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_canonical_attributes_tenant"),
        CheckConstraint("entity IN ('PROFILE', 'EVENT')", name="ck_canonical_attributes_entity"),
        CheckConstraint(
            "personal_class IN ('NONE', 'DIRECT_IDENTIFIER', 'QUASI_IDENTIFIER', 'SENSITIVE')",
            name="ck_canonical_attributes_personal_class",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    attribute: Mapped[str] = mapped_column(String(80), nullable=False)
    entity: Mapped[str] = mapped_column(String(16), nullable=False)
    data_type: Mapped[str] = mapped_column(String(16), nullable=False)
    personal_class: Mapped[str] = mapped_column(String(24), nullable=False)
    identity_key: Mapped[bool] = mapped_column(Boolean, nullable=False)


class CdpConnector(Base):
    __tablename__ = "cdp_connectors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "connector_type", name="uq_cdp_connectors_type"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_cdp_connectors_tenant"),
        CheckConstraint("min_business_days >= 0", name="ck_cdp_connectors_days"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    connector_type: Mapped[str] = mapped_column(String(40), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    cadences: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    min_business_days: Mapped[int] = mapped_column(Integer, nullable=False)


class PiiScanFinding(Base):
    """Identifier types and counts found per page by `pii-scanner-v1`; never the values."""

    __tablename__ = "pii_scan_findings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "agent_run_id",
            "page_number",
            "identifier_type",
            name="uq_pii_scan_finding",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "agent_run_id"],
            ["agent_runs.tenant_id", "agent_runs.id"],
            name="fk_pii_scan_findings_agent_run",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_pii_scan_findings_document",
        ),
        CheckConstraint(
            "identifier_type IN ('EMAIL', 'PHONE', 'SSN', 'CARD', 'NO_TEXT_LAYER')",
            name="ck_pii_scan_findings_type",
        ),
        CheckConstraint("occurrences >= 0", name="ck_pii_scan_findings_count"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    identifier_type: Mapped[str] = mapped_column(String(16), nullable=False)
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False)
    scanner_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OnboardingIntakeKey(Base):
    """Duplicate-detection key for CD-014, one per onboarding document."""

    __tablename__ = "onboarding_intake_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", name="uq_onboarding_intake_key_document"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_onboarding_intake_keys_document",
        ),
        Index(
            "ix_onboarding_intake_keys_lookup",
            "tenant_id",
            "agreement_number",
            "connector_type",
            "source_key",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agreement_number: Mapped[str] = mapped_column(String(40), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[ClaimKeyStatus] = mapped_column(
        enum_type(ClaimKeyStatus, "onboarding_intake_key_status", 16), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PoLine(Base):
    """A purchase-order line copied from the ERP for the certificate slice (ADR 0011)."""

    __tablename__ = "po_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", "line_number", name="uq_po_lines_line"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_po_lines_tenant"),
        CheckConstraint("status IN ('OPEN', 'CLOSED', 'CANCELLED')", name="ck_po_lines_status"),
        CheckConstraint("ordered_quantity > 0", name="ck_po_lines_quantity"),
        Index("ix_po_lines_lookup", "tenant_id", "po_key", "part_key"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    po_number: Mapped[str] = mapped_column(String(40), nullable=False)
    po_key: Mapped[str] = mapped_column(String(40), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False)
    part_number: Mapped[str] = mapped_column(String(60), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    revision: Mapped[str] = mapped_column(String(16), nullable=False)
    ordered_quantity: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class GoodsReceipt(Base):
    """A goods receipt (lot received into quarantine) copied from the ERP."""

    __tablename__ = "goods_receipts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "receipt_number", "part_key", "lot_key", name="uq_goods_receipts_lot"
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_goods_receipts_tenant"),
        CheckConstraint(
            "status IN ('QUARANTINE', 'RELEASED', 'REJECTED')", name="ck_goods_receipts_status"
        ),
        CheckConstraint("received_quantity > 0", name="ck_goods_receipts_quantity"),
        Index("ix_goods_receipts_lookup", "tenant_id", "po_key", "part_key", "lot_key"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    receipt_number: Mapped[str] = mapped_column(String(40), nullable=False)
    po_number: Mapped[str] = mapped_column(String(40), nullable=False)
    po_key: Mapped[str] = mapped_column(String(40), nullable=False)
    part_number: Mapped[str] = mapped_column(String(60), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    lot_number: Mapped[str] = mapped_column(String(60), nullable=False)
    lot_key: Mapped[str] = mapped_column(String(60), nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class PartRevision(Base):
    """A part revision copied from the PLM system, with its shelf-life requirement."""

    __tablename__ = "part_revisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "part_key", "revision", name="uq_part_revisions_revision"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_part_revisions_tenant"),
        CheckConstraint("status IN ('RELEASED', 'SUPERSEDED')", name="ck_part_revisions_status"),
        CheckConstraint(
            "min_shelf_life_days IS NULL OR min_shelf_life_days >= 0",
            name="ck_part_revisions_shelf_life",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    part_number: Mapped[str] = mapped_column(String(60), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    revision: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    min_shelf_life_days: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SpecCharacteristic(Base):
    """One characteristic of a part revision's specification, with inclusive limits."""

    __tablename__ = "spec_characteristics"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "part_key",
            "revision",
            "characteristic",
            name="uq_spec_characteristics_name",
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_spec_characteristics_tenant"),
        CheckConstraint(
            "lower_limit IS NULL OR upper_limit IS NULL OR lower_limit <= upper_limit",
            name="ck_spec_characteristics_limits",
        ),
        CheckConstraint(
            "lower_limit IS NOT NULL OR upper_limit IS NOT NULL",
            name="ck_spec_characteristics_has_limit",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    part_number: Mapped[str] = mapped_column(String(60), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    revision: Mapped[str] = mapped_column(String(16), nullable=False)
    characteristic: Mapped[str] = mapped_column(String(120), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    lower_limit: Mapped[Decimal | None] = mapped_column(Numeric(19, 6), nullable=True)
    upper_limit: Mapped[Decimal | None] = mapped_column(Numeric(19, 6), nullable=True)


class ApprovedSupplier(Base):
    """Approved supplier list entry: a supplier's approval status for one part."""

    __tablename__ = "approved_suppliers"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "supplier_key", "part_key", name="uq_approved_suppliers_part"
        ),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_approved_suppliers_tenant"),
        CheckConstraint(
            "status IN ('APPROVED', 'CONDITIONAL', 'DISQUALIFIED')",
            name="ck_approved_suppliers_status",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_key: Mapped[str] = mapped_column(String(200), nullable=False)
    part_number: Mapped[str] = mapped_column(String(60), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class CertificateIntakeKey(Base):
    """Duplicate-detection keys for SC-016, one row per certificate document."""

    __tablename__ = "certificate_intake_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", name="uq_certificate_intake_key_document"),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_certificate_intake_keys_document",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "graph_run_id"],
            ["graph_runs.tenant_id", "graph_runs.id"],
            name="fk_certificate_intake_keys_graph_run",
        ),
        Index(
            "ix_certificate_intake_keys_certificate", "tenant_id", "supplier_key", "certificate_key"
        ),
        Index("ix_certificate_intake_keys_lot", "tenant_id", "po_key", "part_key", "lot_key"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    graph_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    supplier_key: Mapped[str] = mapped_column(String(200), nullable=False)
    certificate_key: Mapped[str] = mapped_column(String(80), nullable=False)
    po_key: Mapped[str] = mapped_column(String(40), nullable=False)
    part_key: Mapped[str] = mapped_column(String(60), nullable=False)
    lot_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[ClaimKeyStatus] = mapped_column(
        enum_type(ClaimKeyStatus, "certificate_intake_key_status", 16), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExternalDocumentSource(Base):
    """Where an ingested document came from outside the upload API (a SharePoint item)."""

    __tablename__ = "external_document_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", name="uq_external_document_sources_document"),
        UniqueConstraint(
            "tenant_id",
            "source_system",
            "item_id",
            "content_tag",
            name="uq_external_document_sources_item_version",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["documents.tenant_id", "documents.id"],
            name="fk_external_document_sources_document",
        ),
        CheckConstraint(
            "source_system IN ('SHAREPOINT')", name="ck_external_document_sources_system"
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_system: Mapped[str] = mapped_column(String(32), nullable=False)
    drive_id: Mapped[str] = mapped_column(String(200), nullable=False)
    item_id: Mapped[str] = mapped_column(String(200), nullable=False)
    content_tag: Mapped[str] = mapped_column(String(200), nullable=False)
    item_name: Mapped[str] = mapped_column(String(255), nullable=False)
    web_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IntegrationCursor(Base):
    """A resumable position in an external change feed, such as a Graph delta link."""

    __tablename__ = "integration_cursors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source", "scope", name="uq_integration_cursors_scope"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_integration_cursors_tenant"),
    )
    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(400), nullable=False)
    cursor: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
