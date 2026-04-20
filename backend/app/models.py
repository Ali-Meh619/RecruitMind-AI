from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def uuid_text() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(String, nullable=False)
    file_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    upload_timestamp: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    parse_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    parsed_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    thumbnail_path: Mapped[str | None] = mapped_column(String, nullable=True)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    chunks: Mapped[list["ResumeChunk"]] = relationship(back_populates="resume", cascade="all, delete-orphan")
    evaluations: Mapped[list["Evaluation"]] = relationship(back_populates="resume", cascade="all, delete-orphan")
    job_candidates: Mapped[list["JobCandidate"]] = relationship(back_populates="resume", cascade="all, delete-orphan")
    analysis_run_items: Mapped[list["AnalysisRunItem"]] = relationship(back_populates="resume", cascade="all, delete-orphan")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="resume", cascade="all, delete-orphan")

    @property
    def active_roles(self) -> list[dict[str, object]]:
        active_candidates = [candidate for candidate in self.job_candidates if candidate.is_active]
        active_candidates.sort(
            key=lambda candidate: candidate.updated_at or candidate.created_at or utc_now(),
            reverse=True,
        )
        return [
            {
                "job_id": candidate.job_id,
                "job_title": candidate.job.title if candidate.job else None,
                "stage": candidate.stage,
                "updated_at": candidate.updated_at,
            }
            for candidate in active_candidates
        ]

    @property
    def active_role_count(self) -> int:
        return len(self.active_roles)


class ResumeChunk(Base):
    __tablename__ = "resume_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    resume_id: Mapped[str] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    section: Mapped[str] = mapped_column(String, nullable=False, default="general")
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_kind: Mapped[str] = mapped_column(String, nullable=False, default="section")
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    resume: Mapped[Resume] = relationship(back_populates="chunks")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    title: Mapped[str] = mapped_column(String, nullable=False)
    department: Mapped[str | None] = mapped_column(String, nullable=True)
    seniority_level: Mapped[str | None] = mapped_column(String, nullable=True)
    description_text: Mapped[str] = mapped_column(Text, nullable=False)
    required_skills: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    preferred_skills: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    embedding_id: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    evaluations: Mapped[list["Evaluation"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    job_candidates: Mapped[list["JobCandidate"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    monitors: Mapped[list["JobMonitor"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class JobCandidate(Base):
    __tablename__ = "job_candidates"
    __table_args__ = (UniqueConstraint("job_id", "resume_id", name="uq_job_candidate"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    resume_id: Mapped[str] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String, default="sourced", nullable=False)
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    job: Mapped[Job] = relationship(back_populates="job_candidates")
    resume: Mapped[Resume] = relationship(back_populates="job_candidates")
    analysis_run_items: Mapped[list["AnalysisRunItem"]] = relationship(back_populates="job_candidate")


class Evaluation(Base):
    __tablename__ = "evaluations"
    __table_args__ = (UniqueConstraint("resume_id", "job_id", name="uq_resume_job"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    resume_id: Mapped[str] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String, nullable=True)
    skill_match_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    experience_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    anomalies: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    agent_reasoning: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    dimension_scores: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evidence_claims: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    job_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    structured_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    reviewer_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    additional_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    resume: Mapped[Resume] = relationship(back_populates="evaluations")
    job: Mapped[Job] = relationship(back_populates="evaluations")
    reviews: Mapped[list["Review"]] = relationship(back_populates="evaluation", cascade="all, delete-orphan")
    analysis_run_items: Mapped[list["AnalysisRunItem"]] = relationship(back_populates="evaluation")


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    trigger: Mapped[str] = mapped_column(String, default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String, default="queued", nullable=False)
    requested_by: Mapped[str] = mapped_column(String, default="system", nullable=False)
    additional_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    resume_scope_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    total_candidates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_candidates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_candidates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    job: Mapped[Job] = relationship(back_populates="analysis_runs")
    items: Mapped[list["AnalysisRunItem"]] = relationship(back_populates="analysis_run", cascade="all, delete-orphan")


class AnalysisRunItem(Base):
    __tablename__ = "analysis_run_items"
    __table_args__ = (UniqueConstraint("analysis_run_id", "resume_id", name="uq_analysis_run_resume"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    job_candidate_id: Mapped[str | None] = mapped_column(ForeignKey("job_candidates.id", ondelete="SET NULL"), nullable=True, index=True)
    resume_id: Mapped[str] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    evaluation_id: Mapped[str | None] = mapped_column(ForeignKey("evaluations.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String, default="queued", nullable=False)
    error_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommendation: Mapped[str | None] = mapped_column(String, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="items")
    job_candidate: Mapped[JobCandidate | None] = relationship(back_populates="analysis_run_items")
    resume: Mapped[Resume] = relationship(back_populates="analysis_run_items")
    evaluation: Mapped[Evaluation | None] = relationship(back_populates="analysis_run_items")


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    evaluation_id: Mapped[str] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    additional_analysis_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_id: Mapped[str] = mapped_column(String, default="human", nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    evaluation: Mapped[Evaluation] = relationship(back_populates="reviews")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String, nullable=False)
    actor: Mapped[str] = mapped_column(String, default="system", nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    title: Mapped[str] = mapped_column(String, default="New conversation", nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    answer_mode: Mapped[str] = mapped_column(String, default="recruiting", nullable=False)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=True, index=True)
    resume_id: Mapped[str | None] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String, default="system", nullable=False)
    last_message_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    job: Mapped[Job | None] = relationship(back_populates="conversations")
    resume: Mapped[Resume | None] = relationship(back_populates="conversations")
    turns: Mapped[list["ConversationTurn"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")


class ConversationTurn(Base):
    __tablename__ = "conversation_turns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    answer_mode: Mapped[str] = mapped_column(String, default="recruiting", nullable=False)
    citations_json: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    tool_calls_log: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    conversation: Mapped[Conversation] = relationship(back_populates="turns")


class JobMonitor(Base):
    __tablename__ = "job_monitors"
    __table_args__ = (UniqueConstraint("job_id", "kind", name="uq_job_monitor_kind"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid_text)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="enabled", nullable=False)
    frequency: Mapped[str] = mapped_column(String, default="manual", nullable=False)
    config_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    latest_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_snapshot_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    recommended_actions_json: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String, default="human_reviewer", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    job: Mapped[Job] = relationship(back_populates="monitors")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls_log: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
