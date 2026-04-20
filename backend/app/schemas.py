from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StructuredProfile(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    years_experience: float | str = 0
    summary: str | None = None
    companies: list[str] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    work_history: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    profile_highlights: list[str] = Field(default_factory=list)
    domain_expertise: list[str] = Field(default_factory=list)


class ResumeChunkRead(BaseModel):
    id: int
    section: str
    page_number: int | None = None
    chunk_index: int
    chunk_kind: str
    token_count: int
    text: str
    metadata_json: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True)


class EvaluationRead(BaseModel):
    id: str
    resume_id: str
    job_id: str
    match_score: float | None = None
    confidence_score: float | None = None
    recommendation: str | None = None
    skill_match_detail: dict[str, Any] | None = None
    experience_summary: str | None = None
    anomalies: list[str] | None = None
    agent_reasoning: list[dict[str, Any]] | None = None
    evidence: dict[str, Any] | None = None
    dimension_scores: dict[str, Any] | None = None
    evidence_claims: list[dict[str, Any]] | None = None
    job_snapshot: dict[str, Any] | None = None
    structured_output: dict[str, Any] | None = None
    status: str
    reviewer_status: str
    additional_prompt: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ResumeRoleAssignmentRead(BaseModel):
    job_id: str
    job_title: str | None = None
    stage: str
    updated_at: datetime | None = None


class ResumeRead(BaseModel):
    id: str
    filename: str
    upload_timestamp: datetime
    parse_status: str
    parse_error: str | None = None
    parsed_data: StructuredProfile | dict[str, Any] | None = None
    active_role_count: int = 0
    active_roles: list[ResumeRoleAssignmentRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    evaluations: list[EvaluationRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ResumeListItem(BaseModel):
    id: str
    filename: str
    parse_status: str
    parse_error: str | None = None
    upload_timestamp: datetime
    parsed_data: StructuredProfile | dict[str, Any] | None = None
    active_role_count: int = 0
    active_roles: list[ResumeRoleAssignmentRead] = Field(default_factory=list)
    evaluations: list[EvaluationRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class JobCreate(BaseModel):
    title: str
    department: str | None = None
    seniority_level: str | None = None
    description_text: str
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    is_active: bool = True


class JobUpdate(BaseModel):
    title: str | None = None
    department: str | None = None
    seniority_level: str | None = None
    description_text: str | None = None
    required_skills: list[str] | None = None
    preferred_skills: list[str] | None = None
    is_active: bool | None = None


class JobRead(BaseModel):
    id: str
    title: str
    department: str | None = None
    seniority_level: str | None = None
    description_text: str
    required_skills: list[str] | None = None
    preferred_skills: list[str] | None = None
    embedding_id: str | None = None
    version: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    evaluations: list[EvaluationRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class JobCandidateCreate(BaseModel):
    resume_ids: list[str]
    source: str | None = None
    stage: str = "sourced"


class JobCandidateUpdate(BaseModel):
    stage: str | None = None
    source: str | None = None
    note: str | None = None
    is_active: bool | None = None


class JobCandidateRead(BaseModel):
    id: str
    job_id: str
    resume_id: str
    stage: str
    source: str | None = None
    note: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    resume: ResumeListItem
    latest_evaluation: EvaluationRead | None = None

    model_config = ConfigDict(from_attributes=True)


class AnalysisRunItemRead(BaseModel):
    id: int
    analysis_run_id: str
    job_candidate_id: str | None = None
    resume_id: str
    evaluation_id: str | None = None
    status: str
    error_text: str | None = None
    match_score: float | None = None
    confidence_score: float | None = None
    recommendation: str | None = None
    summary: str | None = None
    snapshot_json: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    resume: ResumeListItem | None = None

    model_config = ConfigDict(from_attributes=True)


class AnalysisRunRead(BaseModel):
    id: str
    job_id: str
    trigger: str
    status: str
    requested_by: str
    additional_prompt: str | None = None
    resume_scope_json: list[str] | None = None
    total_candidates: int
    completed_candidates: int
    failed_candidates: int
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    items: list[AnalysisRunItemRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class AnalysisRunCreate(BaseModel):
    resume_ids: list[str] | None = None
    additional_prompt: str | None = None
    trigger: str = "manual"
    requested_by: str = "human_reviewer"


class JobEnhancementResponse(BaseModel):
    improved_description: str
    suggested_required_skills: list[str]
    suggested_preferred_skills: list[str]
    missing_requirements: list[str]


class AnalyzeJobRequest(BaseModel):
    job_id: str | None = None
    resume_ids: list[str] | None = None
    additional_prompt: str | None = None


class CompareRequest(BaseModel):
    resume_ids: list[str]
    job_id: str


class CompareCandidateEntry(BaseModel):
    resume_id: str
    candidate_name: str
    score: float
    recommendation: str
    strengths: list[str]
    gaps: list[str]


class CompareResponse(BaseModel):
    job_id: str
    candidates: list[CompareCandidateEntry]


class ReviewCreate(BaseModel):
    evaluation_id: str
    decision: str
    reviewer_note: str | None = None
    additional_analysis_prompt: str | None = None
    reviewer_id: str = "human"


class ReviewRead(BaseModel):
    id: str
    evaluation_id: str
    decision: str
    reviewer_note: str | None = None
    additional_analysis_prompt: str | None = None
    reviewer_id: str
    decided_at: datetime

    model_config = ConfigDict(from_attributes=True)


class JobMonitorCreate(BaseModel):
    kind: Literal["strong_new_applicants", "stalled_candidates", "daily_digest"]
    status: Literal["enabled", "disabled"] = "enabled"
    frequency: Literal["manual", "daily"] = "manual"
    config_json: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "human_reviewer"


class JobMonitorUpdate(BaseModel):
    status: Literal["enabled", "disabled"] | None = None
    frequency: Literal["manual", "daily"] | None = None
    config_json: dict[str, Any] | None = None


class JobMonitorRead(BaseModel):
    id: str
    job_id: str
    kind: str
    status: str
    frequency: str
    config_json: dict[str, Any] | None = None
    latest_summary: str | None = None
    latest_snapshot_json: dict[str, Any] | None = None
    recommended_actions_json: list[dict[str, Any]] | None = None
    last_evaluated_at: datetime | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OutreachDraftRead(BaseModel):
    job_id: str
    candidate_id: str
    resume_id: str
    candidate_name: str
    subject: str
    body: str


class AuditLogRead(BaseModel):
    id: int
    entity_type: str
    entity_id: str
    action: str
    actor: str
    metadata_json: dict[str, Any] | None = None
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatHistoryItem(BaseModel):
    role: str
    content: str


class ConversationCreate(BaseModel):
    title: str | None = None
    job_id: str | None = None
    resume_id: str | None = None
    created_by: str = "human_reviewer"


class ConversationTurnRead(BaseModel):
    id: int
    conversation_id: str
    role: str
    content: str
    answer_mode: str
    citations_json: list[dict[str, Any]] | None = None
    tool_calls_log: list[dict[str, Any]] | None = None
    metadata_json: dict[str, Any] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationRead(BaseModel):
    id: str
    title: str
    status: str
    answer_mode: str
    job_id: str | None = None
    resume_id: str | None = None
    created_by: str
    last_message_preview: str | None = None
    created_at: datetime
    updated_at: datetime
    turns: list[ConversationTurnRead] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ChatPlaybook(BaseModel):
    id: str
    label: str
    description: str
    operating_mode: str
    prompt: str


class ChatSuggestionResponse(BaseModel):
    suggestions: list[str] = Field(default_factory=list)
    playbooks: list[ChatPlaybook] = Field(default_factory=list)


class ChatRequest(BaseModel):
    message: str
    history: list[ChatHistoryItem] = Field(default_factory=list)
    session_id: str | None = None
    conversation_id: str | None = None
    selected_job_id: str | None = None
    selected_resume_id: str | None = None
    operating_mode: str = "ask"
    playbook_id: str | None = None


class AnalyticsOverview(BaseModel):
    total_resumes: int
    total_jobs: int
    total_evaluations: int
    completed_evaluations: int
    average_match_score: float
    approval_rate: float
    low_confidence_count: int
    anomaly_flag_count: int


class SkillFrequencyPoint(BaseModel):
    skill: str
    frequency: int


class ScoreDistributionPoint(BaseModel):
    bucket: str
    count: int


class HealthResponse(BaseModel):
    status: str
    app: str
    llm_provider: str
    embedding_provider: str
    vector_store: str
    llm_mode: str
    embedding_mode: str
    openai_configured: bool
