from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload
from sse_starlette.sse import EventSourceResponse

from app.agents import ResumeAnalysisAgent, candidate_name_from_resume
from app.config import get_settings
from app.copilot import RecruiterCopilot, build_chat_playbooks, build_chat_suggestions
from app.db import SessionLocal, get_db, init_db
from app.models import AnalysisRun, AnalysisRunItem, AuditLog, Conversation, ConversationTurn, Evaluation, Job, JobCandidate, JobMonitor, Resume, ResumeChunk, Review
from app.pipeline import compute_sha256, normalize_skill
from app.schemas import (
    AnalyzeJobRequest,
    AnalysisRunCreate,
    AnalysisRunItemRead,
    AnalysisRunRead,
    AnalyticsOverview,
    AuditLogRead,
    ChatRequest,
    ChatSuggestionResponse,
    CompareRequest,
    CompareResponse,
    ConversationCreate,
    ConversationRead,
    ConversationTurnRead,
    HealthResponse,
    JobCreate,
    JobCandidateCreate,
    JobCandidateRead,
    JobCandidateUpdate,
    JobMonitorCreate,
    JobMonitorRead,
    JobMonitorUpdate,
    JobEnhancementResponse,
    JobRead,
    JobUpdate,
    OutreachDraftRead,
    EvaluationRead,
    ResumeChunkRead,
    ResumeListItem,
    ResumeRead,
    ReviewCreate,
    ReviewRead,
    ScoreDistributionPoint,
    SkillFrequencyPoint,
)
from app.services import ServiceContainer, build_services


settings = get_settings()
DEFAULT_ACTOR = "workspace_user"


def utc_now() -> datetime:
    return datetime.now(UTC)


def unique_strings_in_order(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def resolve_resume_file_path(resume: Resume) -> Path | None:
    candidate_paths: list[Path] = []
    if resume.file_path:
        stored_path = Path(resume.file_path)
        candidate_paths.append(stored_path if stored_path.is_absolute() else settings.resolve_path(resume.file_path))
    if resume.filename:
        candidate_paths.append(settings.upload_path / f"{resume.id}.pdf")
        candidate_paths.append(settings.upload_path / resume.filename)

    seen: set[str] = set()
    for path in candidate_paths:
        normalized = path.as_posix()
        if normalized in seen:
            continue
        seen.add(normalized)
        if path.exists() and path.is_file():
            return path
    return None


def latest_evaluation_for(db: Session, *, job_id: str, resume_id: str) -> Evaluation | None:
    return db.scalars(
        select(Evaluation)
        .where(Evaluation.job_id == job_id, Evaluation.resume_id == resume_id)
        .order_by(desc(Evaluation.updated_at))
    ).first()


def serialize_job_candidate(db: Session, job_candidate: JobCandidate) -> JobCandidateRead:
    latest_evaluation = latest_evaluation_for(db, job_id=job_candidate.job_id, resume_id=job_candidate.resume_id)
    return JobCandidateRead(
        id=job_candidate.id,
        job_id=job_candidate.job_id,
        resume_id=job_candidate.resume_id,
        stage=job_candidate.stage,
        source=job_candidate.source,
        note=job_candidate.note,
        is_active=job_candidate.is_active,
        created_at=job_candidate.created_at,
        updated_at=job_candidate.updated_at,
        resume=ResumeListItem.model_validate(job_candidate.resume),
        latest_evaluation=EvaluationRead.model_validate(latest_evaluation) if latest_evaluation else None,
    )


def serialize_analysis_run(db: Session, run: AnalysisRun) -> AnalysisRunRead:
    items = db.scalars(
        select(AnalysisRunItem).where(AnalysisRunItem.analysis_run_id == run.id).order_by(AnalysisRunItem.id)
    ).all()
    return AnalysisRunRead(
        id=run.id,
        job_id=run.job_id,
        trigger=run.trigger,
        status=run.status,
        requested_by=run.requested_by,
        additional_prompt=run.additional_prompt,
        resume_scope_json=run.resume_scope_json,
        total_candidates=run.total_candidates,
        completed_candidates=run.completed_candidates,
        failed_candidates=run.failed_candidates,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        items=[
            AnalysisRunItemRead(
                id=item.id,
                analysis_run_id=item.analysis_run_id,
                job_candidate_id=item.job_candidate_id,
                resume_id=item.resume_id,
                evaluation_id=item.evaluation_id,
                status=item.status,
                error_text=item.error_text,
                match_score=item.match_score,
                confidence_score=item.confidence_score,
                recommendation=item.recommendation,
                summary=item.summary,
                snapshot_json=item.snapshot_json,
                created_at=item.created_at,
                updated_at=item.updated_at,
                completed_at=item.completed_at,
                resume=ResumeListItem.model_validate(item.resume) if item.resume else None,
            )
            for item in items
        ],
    )


def serialize_conversation(conversation: Conversation, *, include_turns: bool) -> ConversationRead:
    turns = sorted(conversation.turns, key=lambda turn: turn.created_at) if include_turns else []
    return ConversationRead(
        id=conversation.id,
        title=conversation.title,
        status=conversation.status,
        answer_mode=conversation.answer_mode,
        job_id=conversation.job_id,
        resume_id=conversation.resume_id,
        created_by=conversation.created_by,
        last_message_preview=conversation.last_message_preview,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        turns=[ConversationTurnRead.model_validate(turn) for turn in turns],
    )


def serialize_job_monitor(monitor: JobMonitor) -> JobMonitorRead:
    return JobMonitorRead.model_validate(monitor)


def normalize_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def candidate_monitor_snapshot(db: Session, candidate: JobCandidate) -> dict[str, object]:
    evaluation = latest_evaluation_for(db, job_id=candidate.job_id, resume_id=candidate.resume_id)
    if evaluation and evaluation.status != "complete":
        evaluation = None
    name = candidate_name_from_resume(candidate.resume) if candidate.resume else candidate.resume_id
    return {
        "candidate_id": candidate.id,
        "resume_id": candidate.resume_id,
        "candidate_name": name,
        "stage": candidate.stage,
        "match_score": evaluation.match_score if evaluation else None,
        "recommendation": evaluation.recommendation if evaluation else None,
        "reviewer_status": evaluation.reviewer_status if evaluation else None,
    }


def build_required_skill_coverage(candidates: list[JobCandidate], job: Job) -> list[dict[str, object]]:
    candidate_skill_pool: set[str] = set()
    for candidate in candidates:
        for skill in (candidate.resume.parsed_data or {}).get("skills", []) if candidate.resume else []:
            candidate_skill_pool.add(normalize_skill(skill))

    return [
        {
            "skill": skill,
            "covered": normalize_skill(skill) in candidate_skill_pool,
        }
        for skill in (job.required_skills or [])
    ]


def latest_evaluations_for_candidates(db: Session, candidates: list[JobCandidate]) -> list[Evaluation]:
    evaluations: list[Evaluation] = []
    for candidate in candidates:
        evaluation = latest_evaluation_for(db, job_id=candidate.job_id, resume_id=candidate.resume_id)
        if evaluation:
            evaluations.append(evaluation)
    return evaluations


def sanitize_monitor_config(kind: str, config: dict[str, object] | None) -> dict[str, object]:
    config = config or {}
    if kind == "strong_new_applicants":
        try:
            min_score = float(config.get("min_score", 85))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="min_score must be numeric") from exc
        return {"min_score": max(0.0, min(min_score, 100.0))}
    if kind == "stalled_candidates":
        try:
            stale_after_hours = int(config.get("stale_after_hours", 24))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="stale_after_hours must be an integer") from exc
        stages = config.get("stages") or ["sourced", "screening", "shortlist", "interview"]
        if not isinstance(stages, list) or not all(isinstance(stage, str) for stage in stages):
            raise HTTPException(status_code=422, detail="stages must be a list of strings")
        return {"stale_after_hours": max(stale_after_hours, 0), "stages": stages}
    return {}


def evaluate_job_monitor(db: Session, monitor: JobMonitor) -> JobMonitor:
    job = db.get(Job, monitor.job_id)
    if not job:
        monitor.latest_summary = "The related role no longer exists."
        monitor.latest_snapshot_json = {"kind": monitor.kind, "candidates": []}
        monitor.recommended_actions_json = []
        monitor.last_evaluated_at = utc_now()
        return monitor

    candidates = db.scalars(
        select(JobCandidate)
        .where(JobCandidate.job_id == job.id, JobCandidate.is_active.is_(True))
        .order_by(desc(JobCandidate.updated_at))
    ).all()
    config = monitor.config_json or {}
    summary = "No monitor summary is available yet."
    snapshot: dict[str, object] = {"kind": monitor.kind}
    actions: list[dict[str, object]] = []

    if monitor.kind == "strong_new_applicants":
        try:
            min_score = float(config.get("min_score", 85))
        except (TypeError, ValueError):
            min_score = 85
        matches: list[tuple[JobCandidate, Evaluation]] = []
        for candidate in candidates:
            evaluation = latest_evaluation_for(db, job_id=job.id, resume_id=candidate.resume_id)
            if not evaluation or evaluation.status != "complete" or evaluation.match_score is None:
                continue
            if (evaluation.match_score or 0) < min_score:
                continue
            if evaluation.reviewer_status in {"approved", "rejected"}:
                continue
            matches.append((candidate, evaluation))
        matches.sort(
            key=lambda item: item[1].match_score or 0,
            reverse=True,
        )
        summary = (
            f"{len(matches)} high-match candidates are ready for attention above {int(min_score)}%."
            if matches
            else f"No candidates currently exceed the {int(min_score)}% high-match threshold."
        )
        snapshot = {
            "kind": monitor.kind,
            "threshold": min_score,
            "candidates": [candidate_monitor_snapshot(db, candidate) for candidate, _ in matches[:6]],
        }
        if matches:
            actions = [
                {
                    "label": "Open review",
                    "route": "/review",
                    "prompt": f"Summarize the strongest candidates above {int(min_score)}% for {job.title}.",
                    "operating_mode": "monitor",
                },
                {
                    "label": "Open candidates",
                    "route": "/candidates",
                    "prompt": f"Show me candidates above {int(min_score)}% for {job.title}.",
                    "operating_mode": "monitor",
                },
            ]
    elif monitor.kind == "stalled_candidates":
        try:
            stale_after_hours = int(config.get("stale_after_hours", 24))
        except (TypeError, ValueError):
            stale_after_hours = 24
        watched_stages = config.get("stages") or ["sourced", "screening", "shortlist", "interview"]
        cutoff = utc_now() - timedelta(hours=stale_after_hours)
        matches = [
            candidate
            for candidate in candidates
            if candidate.stage in watched_stages and (normalize_utc(candidate.updated_at) or utc_now()) <= cutoff
        ]
        summary = (
            f"{len(matches)} candidates have been stalled for more than {stale_after_hours} hours."
            if matches
            else f"No candidates are stalled beyond {stale_after_hours} hours."
        )
        snapshot = {
            "kind": monitor.kind,
            "stale_after_hours": stale_after_hours,
            "candidates": [candidate_monitor_snapshot(db, candidate) for candidate in matches[:6]],
        }
        if matches:
            actions = [
                {
                    "label": "Open candidates",
                    "route": "/candidates",
                    "prompt": f"Which stalled candidates need follow-up first for {job.title}?",
                    "operating_mode": "monitor",
                },
                {
                    "label": "Open review",
                    "route": "/review",
                    "prompt": f"Prepare a follow-up plan for stalled candidates on {job.title}.",
                    "operating_mode": "monitor",
                },
            ]
    else:
        latest_run = db.scalars(select(AnalysisRun).where(AnalysisRun.job_id == job.id).order_by(desc(AnalysisRun.created_at))).first()
        flagged_count = 0
        approved_count = 0
        for candidate in candidates:
            evaluation = latest_evaluation_for(db, job_id=job.id, resume_id=candidate.resume_id)
            if not evaluation or evaluation.status != "complete":
                continue
            if evaluation.reviewer_status == "flagged":
                flagged_count += 1
            if evaluation.reviewer_status == "approved":
                approved_count += 1
        skill_coverage = build_required_skill_coverage(candidates, job)
        missing_skills = [item["skill"] for item in skill_coverage if not item["covered"]]
        summary = (
            f"Daily digest for {job.title}: {len(candidates)} candidates in pool, {flagged_count} flagged, "
            f"{approved_count} approved, latest run {latest_run.status if latest_run else 'not started'}."
        )
        snapshot = {
            "kind": monitor.kind,
            "pool_size": len(candidates),
            "flagged_count": flagged_count,
            "approved_count": approved_count,
            "latest_run_status": latest_run.status if latest_run else "idle",
            "required_skill_gaps": missing_skills,
            "stage_summary": dict(Counter(candidate.stage for candidate in candidates)),
        }
        actions = [
            {
                "label": "Open insights",
                "route": "/insights",
                "prompt": f"Summarize the latest digest for {job.title}.",
                "operating_mode": "monitor",
            },
            {
                "label": "Open review",
                "route": "/review",
                "prompt": f"Which flagged or risky candidates need review next for {job.title}?",
                "operating_mode": "monitor",
            },
        ]
        if missing_skills:
            actions.append(
                {
                    "label": "Open library",
                    "route": "/library",
                    "prompt": f"Which required skills are still missing from the candidate pool for {job.title}?",
                    "operating_mode": "monitor",
                }
            )

    monitor.latest_summary = summary
    monitor.latest_snapshot_json = snapshot
    monitor.recommended_actions_json = actions
    monitor.last_evaluated_at = utc_now()
    return monitor


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin, "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.services = build_services(settings)
    init_db()

    @app.get("/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        services: ServiceContainer = request.app.state.services
        return HealthResponse(
            status="ok",
            app=settings.app_name,
            llm_provider=type(services.llm).__name__,
            embedding_provider=type(services.embedder).__name__,
            vector_store=type(services.vector_store).__name__,
            llm_mode=settings.llm_mode,
            embedding_mode=settings.embedding_mode,
            openai_configured=bool(settings.openai_api_key),
        )

    def get_services(request: Request) -> ServiceContainer:
        return request.app.state.services

    def ensure_job_candidates(
        db: Session,
        *,
        job_id: str,
        resume_ids: list[str],
        source: str | None = None,
        stage: str = "sourced",
    ) -> list[JobCandidate]:
        existing = db.scalars(select(JobCandidate).where(JobCandidate.job_id == job_id)).all()
        existing_by_resume = {item.resume_id: item for item in existing}
        created: list[JobCandidate] = []
        for resume_id in resume_ids:
            candidate = existing_by_resume.get(resume_id)
            if candidate:
                if not candidate.is_active:
                    candidate.is_active = True
                if source and not candidate.source:
                    candidate.source = source
                continue
            candidate = JobCandidate(job_id=job_id, resume_id=resume_id, source=source, stage=stage)
            db.add(candidate)
            created.append(candidate)
        if created:
            db.flush()
        return [existing_by_resume.get(resume_id) or next(item for item in created if item.resume_id == resume_id) for resume_id in resume_ids]

    def create_analysis_run_record(
        db: Session,
        *,
        job_id: str,
        resume_ids: list[str],
        additional_prompt: str | None,
        trigger: str,
        requested_by: str,
    ) -> AnalysisRun:
        resume_ids = unique_strings_in_order(resume_ids)
        candidates = ensure_job_candidates(db, job_id=job_id, resume_ids=resume_ids, source="role_pool")
        run = AnalysisRun(
            job_id=job_id,
            trigger=trigger,
            status="queued",
            requested_by=requested_by,
            additional_prompt=additional_prompt,
            resume_scope_json=resume_ids,
            total_candidates=len(resume_ids),
        )
        db.add(run)
        db.flush()
        candidate_by_resume = {candidate.resume_id: candidate for candidate in candidates}
        db.add_all(
            [
                AnalysisRunItem(
                    analysis_run_id=run.id,
                    job_candidate_id=candidate_by_resume.get(resume_id).id if candidate_by_resume.get(resume_id) else None,
                    resume_id=resume_id,
                )
                for resume_id in resume_ids
            ]
        )
        db.flush()
        return run

    def refresh_pool_rankings(db: Session, *, run_id: str, job_id: str, resume_scope: list[str]) -> None:
        candidate_resume_ids = [
            candidate.resume_id
            for candidate in db.scalars(
                select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            ).all()
        ]
        if not candidate_resume_ids:
            candidate_resume_ids = resume_scope
        if not candidate_resume_ids:
            return
        evaluations = [
            evaluation
            for resume_id in candidate_resume_ids
            if (evaluation := latest_evaluation_for(db, job_id=job_id, resume_id=resume_id))
            and evaluation.status == "complete"
        ]
        evaluations.sort(
            key=lambda evaluation: (
                evaluation.match_score or 0,
                evaluation.confidence_score or 0,
                normalize_utc(evaluation.updated_at) or utc_now(),
            ),
            reverse=True,
        )
        rank_by_resume = {evaluation.resume_id: index + 1 for index, evaluation in enumerate(evaluations)}
        items = db.scalars(select(AnalysisRunItem).where(AnalysisRunItem.analysis_run_id == run_id)).all()
        item_by_resume = {item.resume_id: item for item in items}
        for evaluation in evaluations:
            pool_block = {"rank": rank_by_resume[evaluation.resume_id], "pool_size": len(evaluations)}
            structured_output = dict(evaluation.structured_output or {})
            structured_output["pool"] = pool_block
            evidence = dict(evaluation.evidence or {})
            evidence["pool_rank"] = pool_block["rank"]
            evidence["pool_size"] = pool_block["pool_size"]
            evaluation.structured_output = structured_output
            evaluation.evidence = evidence
            item = item_by_resume.get(evaluation.resume_id)
            if item:
                item.snapshot_json = {**(item.snapshot_json or {}), "pool": pool_block}
        db.flush()

    async def analyze_run(services: ServiceContainer, *, run_id: str) -> None:
        db = SessionLocal()
        run = db.get(AnalysisRun, run_id)
        if not run:
            db.close()
            return
        run.status = "running"
        run.started_at = utc_now()
        db.commit()
        item_ids = [item.id for item in db.scalars(select(AnalysisRunItem).where(AnalysisRunItem.analysis_run_id == run.id)).all()]
        first_resume_id: str | None = None
        if len(item_ids) == 1:
            first_item = db.get(AnalysisRunItem, item_ids[0])
            first_resume_id = first_item.resume_id if first_item else None
        await services.emit_analysis_event(
            run.job_id,
            event_type="analysis_run_started",
            message=f"Analysis run started for {run.total_candidates} candidates",
            resume_id=first_resume_id,
            extra={"run_id": run.id, "total_candidates": run.total_candidates},
        )
        db.close()

        async def analyze_one(item_id: int) -> None:
            await services.analysis_semaphore.acquire()
            db = SessionLocal()
            try:
                item = db.get(AnalysisRunItem, item_id)
                if not item:
                    return
                run = db.get(AnalysisRun, run_id)
                if not run:
                    return
                item.status = "running"
                db.commit()
                agent = ResumeAnalysisAgent(services, db)
                evaluation = await agent.analyze(item.resume_id, run.job_id, additional_prompt=run.additional_prompt)
                item = db.get(AnalysisRunItem, item_id)
                if not item:
                    return
                item.status = "completed"
                item.evaluation_id = evaluation.id
                item.match_score = evaluation.match_score
                item.confidence_score = evaluation.confidence_score
                item.recommendation = evaluation.recommendation
                item.summary = evaluation.experience_summary
                item.snapshot_json = {
                    "summary": evaluation.experience_summary,
                    "strengths": (evaluation.structured_output or {}).get("strengths", []),
                    "gaps": (evaluation.structured_output or {}).get("gaps", []),
                    "dimensions": evaluation.dimension_scores or {},
                    "claims": evaluation.evidence_claims or [],
                }
                item.completed_at = utc_now()
                db.commit()
                resume = db.get(Resume, item.resume_id)
                await services.emit_analysis_event(
                    run.job_id if run else "",
                    event_type="candidate_complete",
                    message=f"Completed analysis for {candidate_name_from_resume(resume) if resume else item.resume_id}",
                    resume_id=item.resume_id,
                    candidate_name=candidate_name_from_resume(resume) if resume else None,
                    extra={"run_id": run_id, "match_score": evaluation.match_score},
                )
            except Exception as exc:
                db.rollback()
                item = db.get(AnalysisRunItem, item_id)
                run = db.get(AnalysisRun, run_id)
                resume = db.get(Resume, item.resume_id) if item else None
                if item:
                    item.status = "error"
                    item.error_text = str(exc)
                    item.completed_at = utc_now()
                services.audit(
                    db,
                    entity_type="analysis_run",
                    entity_id=run_id,
                    action="candidate_error",
                    metadata={"error": str(exc), "resume_id": item.resume_id if item else None, "job_id": run.job_id if run else None},
                )
                db.commit()
                await services.emit_analysis_event(
                    run.job_id if run else "",
                    event_type="candidate_error",
                    message=str(exc),
                    resume_id=item.resume_id if item else None,
                    candidate_name=candidate_name_from_resume(resume) if resume else None,
                    extra={"run_id": run_id},
                )
            finally:
                db.close()
                services.analysis_semaphore.release()

        await asyncio.gather(*(analyze_one(item_id) for item_id in item_ids))

        db = SessionLocal()
        try:
            run = db.get(AnalysisRun, run_id)
            if not run:
                return
            items = db.scalars(select(AnalysisRunItem).where(AnalysisRunItem.analysis_run_id == run.id)).all()
            run.completed_candidates = sum(1 for item in items if item.status == "completed")
            run.failed_candidates = sum(1 for item in items if item.status == "error")
            run.status = "completed" if run.failed_candidates == 0 else "partial"
            run.completed_at = utc_now()
            refresh_pool_rankings(db, run_id=run.id, job_id=run.job_id, resume_scope=run.resume_scope_json or [])
            services.audit(
                db,
                entity_type="analysis_run",
                entity_id=run.id,
                action="completed",
                metadata={
                    "job_id": run.job_id,
                    "completed_candidates": run.completed_candidates,
                    "failed_candidates": run.failed_candidates,
                },
            )
            db.commit()
            await services.emit_analysis_event(
                run.job_id,
                event_type="analysis_run_complete",
                message=f"Analysis run completed for {run.completed_candidates} candidates",
                extra={"run_id": run.id, "completed_candidates": run.completed_candidates, "failed_candidates": run.failed_candidates},
            )
        finally:
            db.close()

    @app.get(f"{settings.api_prefix}/resumes/", response_model=list[ResumeListItem])
    def list_resumes(db: Annotated[Session, Depends(get_db)]) -> list[Resume]:
        return db.scalars(
            select(Resume)
            .options(selectinload(Resume.job_candidates).selectinload(JobCandidate.job))
            .order_by(desc(Resume.upload_timestamp))
        ).all()

    @app.post(f"{settings.api_prefix}/resumes/upload", response_model=list[ResumeRead])
    async def upload_resumes(
        request: Request,
        background_tasks: BackgroundTasks,
        db: Annotated[Session, Depends(get_db)],
        files: list[UploadFile] = File(...),
    ) -> list[Resume]:
        services: ServiceContainer = request.app.state.services
        prepared_files: list[tuple[str, bytes]] = []
        for file in files:
            filename = file.filename or f"resume-{uuid4().hex}.pdf"
            if not filename.lower().endswith(".pdf"):
                raise HTTPException(status_code=400, detail=f"{filename} is not a PDF")

            chunks: list[bytes] = []
            total_bytes = 0
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"{filename} exceeds the {settings.max_upload_bytes // (1024 * 1024)} MB upload limit",
                    )
                chunks.append(chunk)
            content = b"".join(chunks)
            if content.startswith(b"\xef\xbb\xbf"):
                content = content[3:]
            header = content[:2048]
            if not header.lstrip().startswith(b"%PDF-"):
                raise HTTPException(status_code=400, detail=f"{filename} is not a valid PDF")
            prepared_files.append((filename, content))

        created: list[Resume] = []
        for filename, content in prepared_files:
            temp_hash = hashlib.sha256(content).hexdigest()
            existing = db.scalars(select(Resume).where(Resume.file_hash == temp_hash)).first()
            if existing:
                if existing.parse_status in {"failed", "needs_ocr"}:
                    destination = settings.upload_path / f"{existing.id}.pdf"
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(content)
                    existing.filename = filename
                    existing.file_path = destination.as_posix()
                    existing.parse_status = "pending"
                    existing.parse_error = None
                    existing.raw_text = None
                    existing.parsed_data = None
                    existing.thumbnail_path = None
                    services.audit(
                        db,
                        entity_type="resume",
                        entity_id=existing.id,
                        action="requeued",
                        metadata={"filename": filename},
                    )
                    db.commit()
                    db.refresh(existing)
                    created.append(existing)
                    background_tasks.add_task(services.process_resume, existing.id)
                    continue
                created.append(existing)
                continue

            resume_id = str(uuid4())
            destination = settings.upload_path / f"{resume_id}.pdf"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            file_hash = compute_sha256(destination)

            resume = Resume(
                id=resume_id,
                filename=filename,
                file_path=destination.as_posix(),
                file_hash=file_hash,
                parse_status="pending",
            )
            db.add(resume)
            services.audit(
                db,
                entity_type="resume",
                entity_id=resume_id,
                action="created",
                metadata={"filename": filename},
            )
            db.commit()
            db.refresh(resume)
            created.append(resume)
            background_tasks.add_task(services.process_resume, resume.id)
        return created

    @app.get(f"{settings.api_prefix}/resumes/{{resume_id}}", response_model=ResumeRead)
    def get_resume(resume_id: str, db: Annotated[Session, Depends(get_db)]) -> Resume:
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        return resume

    @app.post(f"{settings.api_prefix}/resumes/{{resume_id}}/retry", response_model=ResumeRead)
    async def retry_resume(
        resume_id: str,
        request: Request,
        background_tasks: BackgroundTasks,
        db: Annotated[Session, Depends(get_db)],
    ) -> Resume:
        services: ServiceContainer = request.app.state.services
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        if resume.parse_status in {"pending", "processing"}:
            raise HTTPException(status_code=409, detail="Resume is already queued for processing")
        resolved_file = resolve_resume_file_path(resume)
        if resolved_file is None:
            raise HTTPException(status_code=409, detail="Resume file is missing from storage")
        if resume.file_path != resolved_file.as_posix():
            resume.file_path = resolved_file.as_posix()

        resume.parse_status = "pending"
        resume.parse_error = None
        services.audit(db, entity_type="resume", entity_id=resume.id, action="retry_requested")
        db.commit()
        db.refresh(resume)
        background_tasks.add_task(services.process_resume, resume.id)
        return resume

    @app.get(f"{settings.api_prefix}/resumes/{{resume_id}}/pdf")
    def get_resume_pdf(resume_id: str, db: Annotated[Session, Depends(get_db)]) -> FileResponse:
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        resolved_file = resolve_resume_file_path(resume)
        if resolved_file is None:
            raise HTTPException(status_code=404, detail="Resume PDF is unavailable in storage")
        if resume.file_path != resolved_file.as_posix():
            resume.file_path = resolved_file.as_posix()
            db.commit()
        return FileResponse(resolved_file, media_type="application/pdf", filename=resume.filename)

    @app.get(f"{settings.api_prefix}/resumes/{{resume_id}}/chunks", response_model=list[ResumeChunkRead])
    def get_resume_chunks(resume_id: str, db: Annotated[Session, Depends(get_db)]) -> list[ResumeChunk]:
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        return db.scalars(select(ResumeChunk).where(ResumeChunk.resume_id == resume_id).order_by(ResumeChunk.chunk_index)).all()

    @app.delete(f"{settings.api_prefix}/resumes/{{resume_id}}")
    def delete_resume(resume_id: str, request: Request, db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
        services: ServiceContainer = request.app.state.services
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        services.vector_store.delete_records(kind="resume", owner_id=resume_id)
        for path_value in [resume.file_path, resume.thumbnail_path]:
            if path_value:
                file_path = Path(path_value)
                if file_path.exists():
                    file_path.unlink()
        db.delete(resume)
        services.audit(db, entity_type="resume", entity_id=resume_id, action="deleted")
        db.commit()
        return {"status": "deleted"}

    @app.post(f"{settings.api_prefix}/jobs/", response_model=JobRead)
    def create_job(request: Request, payload: JobCreate, db: Annotated[Session, Depends(get_db)]) -> Job:
        services: ServiceContainer = request.app.state.services
        job = Job(**payload.model_dump())
        db.add(job)
        db.flush()
        services.index_job(db, job)
        services.audit(db, entity_type="job", entity_id=job.id, action="created", metadata={"title": job.title})
        db.commit()
        db.refresh(job)
        return job

    @app.get(f"{settings.api_prefix}/jobs/", response_model=list[JobRead])
    def list_jobs(db: Annotated[Session, Depends(get_db)]) -> list[Job]:
        return db.scalars(select(Job).order_by(desc(Job.created_at))).all()

    @app.get(f"{settings.api_prefix}/jobs/{{job_id}}", response_model=JobRead)
    def get_job(job_id: str, db: Annotated[Session, Depends(get_db)]) -> Job:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    @app.put(f"{settings.api_prefix}/jobs/{{job_id}}", response_model=JobRead)
    def update_job(job_id: str, request: Request, payload: JobUpdate, db: Annotated[Session, Depends(get_db)]) -> Job:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")

        changed = False
        for key, value in payload.model_dump(exclude_none=True).items():
            if getattr(job, key) != value:
                setattr(job, key, value)
                changed = True
        if changed:
            job.version += 1
            services.index_job(db, job)
            services.audit(db, entity_type="job", entity_id=job.id, action="updated", metadata={"version": job.version})
        db.commit()
        db.refresh(job)
        return job

    @app.delete(f"{settings.api_prefix}/jobs/{{job_id}}")
    def delete_job(job_id: str, request: Request, db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        services.vector_store.delete_records(kind="job", owner_id=job_id)
        db.delete(job)
        services.audit(db, entity_type="job", entity_id=job_id, action="deleted")
        db.commit()
        return {"status": "deleted"}

    @app.get(f"{settings.api_prefix}/jobs/{{job_id}}/candidates/", response_model=list[JobCandidateRead])
    def list_job_candidates(job_id: str, db: Annotated[Session, Depends(get_db)]) -> list[JobCandidateRead]:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        candidates = db.scalars(
            select(JobCandidate)
            .where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            .order_by(desc(JobCandidate.updated_at), desc(JobCandidate.created_at))
        ).all()
        return [serialize_job_candidate(db, candidate) for candidate in candidates]

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/candidates/", response_model=list[JobCandidateRead])
    def add_job_candidates(
        job_id: str,
        payload: JobCandidateCreate,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> list[JobCandidateRead]:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        resumes = db.scalars(select(Resume).where(Resume.id.in_(payload.resume_ids))).all()
        found_ids = {resume.id for resume in resumes}
        missing_ids = sorted(set(payload.resume_ids) - found_ids)
        if missing_ids:
            raise HTTPException(status_code=404, detail={"message": "Some resumes were not found", "missing_resume_ids": missing_ids})
        ensure_job_candidates(db, job_id=job_id, resume_ids=payload.resume_ids, source=payload.source, stage=payload.stage)
        services.audit(
            db,
            entity_type="job",
            entity_id=job_id,
            action="candidates_added",
            metadata={"resume_ids": payload.resume_ids, "count": len(payload.resume_ids)},
        )
        db.commit()
        candidates = db.scalars(
            select(JobCandidate)
            .where(JobCandidate.job_id == job_id, JobCandidate.resume_id.in_(payload.resume_ids))
            .order_by(desc(JobCandidate.updated_at))
        ).all()
        return [serialize_job_candidate(db, candidate) for candidate in candidates]

    @app.put(f"{settings.api_prefix}/jobs/{{job_id}}/candidates/{{candidate_id}}", response_model=JobCandidateRead)
    def update_job_candidate(
        job_id: str,
        candidate_id: str,
        payload: JobCandidateUpdate,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> JobCandidateRead:
        services: ServiceContainer = request.app.state.services
        candidate = db.get(JobCandidate, candidate_id)
        if not candidate or candidate.job_id != job_id:
            raise HTTPException(status_code=404, detail="Job candidate not found")
        for key, value in payload.model_dump(exclude_none=True).items():
            setattr(candidate, key, value)
        services.audit(
            db,
            entity_type="job_candidate",
            entity_id=candidate.id,
            action="updated",
            metadata=payload.model_dump(exclude_none=True),
        )
        db.commit()
        db.refresh(candidate)
        return serialize_job_candidate(db, candidate)

    @app.delete(f"{settings.api_prefix}/jobs/{{job_id}}/candidates/{{candidate_id}}")
    def remove_job_candidate(
        job_id: str,
        candidate_id: str,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> dict[str, str]:
        services: ServiceContainer = request.app.state.services
        candidate = db.get(JobCandidate, candidate_id)
        if not candidate or candidate.job_id != job_id:
            raise HTTPException(status_code=404, detail="Job candidate not found")
        candidate.is_active = False
        services.audit(
            db,
            entity_type="job_candidate",
            entity_id=candidate.id,
            action="removed_from_pool",
            metadata={"job_id": job_id, "resume_id": candidate.resume_id},
        )
        db.commit()
        return {"status": "removed"}

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/candidates/{{candidate_id}}/outreach-draft", response_model=OutreachDraftRead)
    def draft_candidate_outreach(
        job_id: str,
        candidate_id: str,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> OutreachDraftRead:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        candidate = db.get(JobCandidate, candidate_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if not candidate or candidate.job_id != job_id:
            raise HTTPException(status_code=404, detail="Job candidate not found")

        resume = db.get(Resume, candidate.resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        evaluation = latest_evaluation_for(db, job_id=job_id, resume_id=candidate.resume_id)
        candidate_name = candidate_name_from_resume(resume)
        strengths = ", ".join(((evaluation.structured_output or {}).get("strengths") or [])[:3]) if evaluation else ""
        gaps = ", ".join(((evaluation.structured_output or {}).get("gaps") or [])[:2]) if evaluation else ""
        summary = evaluation.experience_summary if evaluation else (resume.parsed_data or {}).get("summary") or "strong relevant experience"
        subject = f"{job.title} opportunity for {candidate_name}"
        draft_body = (
            f"Hi {candidate_name},\n\n"
            f"I’m reaching out because your background stood out for our {job.title} opening. "
            f"{summary}\n\n"
            f"The role is especially focused on {', '.join(job.required_skills or ['the key role requirements'])}."
            f"{f' Your strengths in {strengths} look especially relevant.' if strengths else ''}"
            f"{f' We would also want to explore {gaps} in more detail.' if gaps else ''}\n\n"
            "If you're open to it, I’d love to share more context and see whether this could be a fit.\n\n"
            "Best,\nRecruitMind AI"
        )
        try:
            body = services.llm.generate_chat_answer(
                {
                    "user_message": f"Draft a recruiter outreach email for {candidate_name}.",
                    "history": [],
                    "answer_mode": "recruiting",
                    "operating_mode": "run",
                    "job_context": {
                        "job_id": job.id,
                        "title": job.title,
                        "required_skills": job.required_skills or [],
                        "preferred_skills": job.preferred_skills or [],
                    },
                    "resume_context": {
                        "resume_id": resume.id,
                        "candidate_name": candidate_name,
                    },
                    "context_layers": {
                        "job_scope": {"title": job.title},
                        "candidate_scope": {
                            "candidate_name": candidate_name,
                            "stage": candidate.stage,
                            "strengths": ((evaluation.structured_output or {}).get("strengths") or [])[:4] if evaluation else [],
                            "gaps": ((evaluation.structured_output or {}).get("gaps") or [])[:3] if evaluation else [],
                        },
                    },
                    "citations": (evaluation.evidence_claims or [])[:3] if evaluation else [],
                    "tool_log": [{"tool": "outreach_draft", "candidate_id": candidate.id}],
                    "draft_answer": draft_body,
                }
            )
        except Exception:
            body = draft_body
        services.audit(
            db,
            entity_type="job_candidate",
            entity_id=candidate.id,
            action="outreach_draft_generated",
            metadata={"job_id": job_id, "resume_id": candidate.resume_id},
        )
        db.commit()
        return OutreachDraftRead(
            job_id=job_id,
            candidate_id=candidate.id,
            resume_id=candidate.resume_id,
            candidate_name=candidate_name,
            subject=subject,
            body=body,
        )

    @app.get(f"{settings.api_prefix}/jobs/{{job_id}}/analysis-runs/", response_model=list[AnalysisRunRead])
    def list_analysis_runs(job_id: str, db: Annotated[Session, Depends(get_db)]) -> list[AnalysisRunRead]:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        runs = db.scalars(select(AnalysisRun).where(AnalysisRun.job_id == job_id).order_by(desc(AnalysisRun.created_at))).all()
        return [serialize_analysis_run(db, run) for run in runs]

    @app.get(f"{settings.api_prefix}/analysis-runs/{{run_id}}", response_model=AnalysisRunRead)
    def get_analysis_run(run_id: str, db: Annotated[Session, Depends(get_db)]) -> AnalysisRunRead:
        run = db.get(AnalysisRun, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Analysis run not found")
        return serialize_analysis_run(db, run)

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/analysis-runs/", response_model=AnalysisRunRead)
    async def create_analysis_run(
        job_id: str,
        payload: AnalysisRunCreate,
        request: Request,
        background_tasks: BackgroundTasks,
        db: Annotated[Session, Depends(get_db)],
    ) -> AnalysisRunRead:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if payload.resume_ids is None:
            candidates = db.scalars(
                select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            ).all()
            resume_ids = [candidate.resume_id for candidate in candidates]
        else:
            resume_ids = unique_strings_in_order(payload.resume_ids)
        if not resume_ids:
            raise HTTPException(status_code=400, detail="This role does not have candidates ready for analysis.")
        resumes = db.scalars(select(Resume).where(Resume.id.in_(resume_ids))).all()
        found_ids = {resume.id for resume in resumes}
        missing_ids = sorted(set(resume_ids) - found_ids)
        if missing_ids:
            raise HTTPException(status_code=404, detail={"message": "Some resumes were not found", "missing_resume_ids": missing_ids})
        blocked = [resume.filename for resume in resumes if resume.parse_status != "done"]
        if blocked:
            raise HTTPException(
                status_code=409,
                detail={"message": "All resumes must finish parsing before analysis", "blocked": blocked},
            )
        run = create_analysis_run_record(
            db,
            job_id=job_id,
            resume_ids=resume_ids,
            additional_prompt=payload.additional_prompt,
            trigger=payload.trigger,
            requested_by=DEFAULT_ACTOR,
        )
        services.audit(
            db,
            entity_type="analysis_run",
            entity_id=run.id,
            action="created",
            metadata={"job_id": job_id, "resume_count": len(resume_ids), "trigger": payload.trigger},
        )
        db.commit()
        background_tasks.add_task(analyze_run, services, run_id=run.id)
        db.refresh(run)
        return serialize_analysis_run(db, run)

    @app.get(f"{settings.api_prefix}/jobs/{{job_id}}/monitors/", response_model=list[JobMonitorRead])
    def list_job_monitors(job_id: str, db: Annotated[Session, Depends(get_db)]) -> list[JobMonitorRead]:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        monitors = db.scalars(select(JobMonitor).where(JobMonitor.job_id == job_id).order_by(desc(JobMonitor.updated_at))).all()
        for monitor in monitors:
            if monitor.status == "enabled":
                evaluate_job_monitor(db, monitor)
        db.commit()
        return [serialize_job_monitor(monitor) for monitor in monitors]

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/monitors/", response_model=JobMonitorRead)
    def create_job_monitor(
        job_id: str,
        payload: JobMonitorCreate,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> JobMonitorRead:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        normalized_config = sanitize_monitor_config(payload.kind, payload.config_json)
        monitor = db.scalars(select(JobMonitor).where(JobMonitor.job_id == job_id, JobMonitor.kind == payload.kind)).first()
        if monitor:
            monitor.status = payload.status
            monitor.frequency = payload.frequency
            monitor.config_json = normalized_config
        else:
            monitor = JobMonitor(
                job_id=job_id,
                kind=payload.kind,
                status=payload.status,
                frequency=payload.frequency,
                config_json=normalized_config,
                created_by=DEFAULT_ACTOR,
            )
            db.add(monitor)
            db.flush()
        if monitor.status == "enabled":
            evaluate_job_monitor(db, monitor)
        services.audit(
            db,
            entity_type="job_monitor",
            entity_id=monitor.id,
            action="created_or_updated",
            metadata={"job_id": job_id, "kind": payload.kind, "frequency": payload.frequency},
        )
        db.commit()
        db.refresh(monitor)
        return serialize_job_monitor(monitor)

    @app.put(f"{settings.api_prefix}/jobs/{{job_id}}/monitors/{{monitor_id}}", response_model=JobMonitorRead)
    def update_job_monitor(
        job_id: str,
        monitor_id: str,
        payload: JobMonitorUpdate,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> JobMonitorRead:
        services: ServiceContainer = request.app.state.services
        monitor = db.get(JobMonitor, monitor_id)
        if not monitor or monitor.job_id != job_id:
            raise HTTPException(status_code=404, detail="Job monitor not found")
        updates = payload.model_dump(exclude_none=True)
        if "config_json" in updates:
            updates["config_json"] = sanitize_monitor_config(monitor.kind, updates["config_json"])
        for key, value in updates.items():
            setattr(monitor, key, value)
        if monitor.status == "enabled":
            evaluate_job_monitor(db, monitor)
        services.audit(
            db,
            entity_type="job_monitor",
            entity_id=monitor.id,
            action="updated",
            metadata=updates,
        )
        db.commit()
        db.refresh(monitor)
        return serialize_job_monitor(monitor)

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/monitors/{{monitor_id}}/evaluate", response_model=JobMonitorRead)
    def evaluate_monitor_endpoint(
        job_id: str,
        monitor_id: str,
        request: Request,
        db: Annotated[Session, Depends(get_db)],
    ) -> JobMonitorRead:
        services: ServiceContainer = request.app.state.services
        monitor = db.get(JobMonitor, monitor_id)
        if not monitor or monitor.job_id != job_id:
            raise HTTPException(status_code=404, detail="Job monitor not found")
        if monitor.status != "enabled":
            raise HTTPException(status_code=409, detail="Enable the monitor before evaluating it")
        evaluate_job_monitor(db, monitor)
        services.audit(
            db,
            entity_type="job_monitor",
            entity_id=monitor.id,
            action="evaluated",
            metadata={"job_id": job_id, "kind": monitor.kind},
        )
        db.commit()
        db.refresh(monitor)
        return serialize_job_monitor(monitor)

    @app.post(f"{settings.api_prefix}/jobs/{{job_id}}/enhance", response_model=JobEnhancementResponse)
    def enhance_job(job_id: str, request: Request, db: Annotated[Session, Depends(get_db)]) -> JobEnhancementResponse:
        services: ServiceContainer = request.app.state.services
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        result = services.llm.enhance_job(job.title, job.description_text, job.required_skills or [])
        return JobEnhancementResponse(**result)

    @app.post(f"{settings.api_prefix}/analyze/resume/{{resume_id}}")
    async def analyze_resume(
        resume_id: str,
        request: Request,
        background_tasks: BackgroundTasks,
        db: Annotated[Session, Depends(get_db)],
        payload: AnalyzeJobRequest | None = None,
    ) -> dict[str, str]:
        resume = db.get(Resume, resume_id)
        if not resume:
            raise HTTPException(status_code=404, detail="Resume not found")
        if resume.parse_status != "done":
            raise HTTPException(status_code=409, detail="Resume must finish parsing before analysis")
        if not payload or not payload.job_id:
            raise HTTPException(status_code=400, detail="job_id is required for single-resume analysis")
        job = db.get(Job, payload.job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        services: ServiceContainer = request.app.state.services
        run = create_analysis_run_record(
            db,
            job_id=job.id,
            resume_ids=[resume_id],
            additional_prompt=payload.additional_prompt,
            trigger="single_candidate",
            requested_by="human_reviewer",
        )
        services.audit(
            db,
            entity_type="analysis_run",
            entity_id=run.id,
            action="created",
            metadata={"job_id": job.id, "resume_count": 1, "trigger": "single_candidate"},
        )
        db.commit()
        background_tasks.add_task(analyze_run, services, run_id=run.id)
        return {"status": "queued", "job_id": job.id, "run_id": run.id}

    @app.post(f"{settings.api_prefix}/analyze/job/{{job_id}}")
    async def analyze_job(
        job_id: str,
        request: Request,
        background_tasks: BackgroundTasks,
        payload: AnalyzeJobRequest,
        db: Annotated[Session, Depends(get_db)],
    ) -> dict[str, str]:
        job = db.get(Job, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if payload.resume_ids is None:
            candidates = db.scalars(
                select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            ).all()
            resume_ids = [candidate.resume_id for candidate in candidates]
            resumes = db.scalars(select(Resume).where(Resume.id.in_(resume_ids))).all() if resume_ids else []
            if not resume_ids:
                raise HTTPException(status_code=400, detail="This role does not have candidates ready for analysis.")
        else:
            if not payload.resume_ids:
                raise HTTPException(status_code=400, detail="resume_ids must not be empty when provided")
            resumes = db.scalars(select(Resume).where(Resume.id.in_(payload.resume_ids))).all()
            requested_ids = set(payload.resume_ids)
            found_ids = {resume.id for resume in resumes}
            missing_ids = sorted(requested_ids - found_ids)
            if missing_ids:
                raise HTTPException(status_code=404, detail={"message": "Some resumes were not found", "missing_resume_ids": missing_ids})
        blocked = [resume.filename for resume in resumes if resume.parse_status != "done"]
        if blocked:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "All resumes must finish parsing before analysis",
                    "blocked": blocked,
                },
            )
        resume_ids = [resume.id for resume in resumes]
        services: ServiceContainer = request.app.state.services
        run = create_analysis_run_record(
            db,
            job_id=job_id,
            resume_ids=resume_ids,
            additional_prompt=payload.additional_prompt,
            trigger="role_batch",
            requested_by="human_reviewer",
        )
        services.audit(
            db,
            entity_type="analysis_run",
            entity_id=run.id,
            action="created",
            metadata={"job_id": job_id, "resume_count": len(resume_ids), "trigger": "role_batch"},
        )
        db.commit()
        background_tasks.add_task(analyze_run, services, run_id=run.id)
        return {"status": "queued", "job_id": job_id, "run_id": run.id}

    @app.post(f"{settings.api_prefix}/analyze/compare", response_model=CompareResponse)
    def compare_candidates(payload: CompareRequest, request: Request, db: Annotated[Session, Depends(get_db)]) -> CompareResponse:
        job = db.get(Job, payload.job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        services: ServiceContainer = request.app.state.services
        agent = ResumeAnalysisAgent(services, db)
        candidates = agent.compare_candidates(db, payload.job_id, payload.resume_ids)
        return CompareResponse(job_id=payload.job_id, candidates=candidates)

    @app.get(f"{settings.api_prefix}/analyze/status/{{job_id}}")
    async def analyze_status(job_id: str, request: Request) -> EventSourceResponse:
        services: ServiceContainer = request.app.state.services

        async def event_generator():
            async for event in services.sse.subscribe(f"analysis:{job_id}"):
                yield {"event": "message", "data": json.dumps(event)}

        return EventSourceResponse(event_generator())

    @app.get(f"{settings.api_prefix}/reviews/", response_model=list[ReviewRead])
    def list_reviews(db: Annotated[Session, Depends(get_db)]) -> list[Review]:
        return db.scalars(select(Review).order_by(desc(Review.decided_at))).all()

    @app.post(f"{settings.api_prefix}/reviews/", response_model=ReviewRead)
    async def create_review(
        review_input: ReviewCreate,
        request: Request,
        background_tasks: BackgroundTasks,
        db: Annotated[Session, Depends(get_db)],
    ) -> Review:
        services: ServiceContainer = request.app.state.services
        evaluation = db.get(Evaluation, review_input.evaluation_id)
        if not evaluation:
            raise HTTPException(status_code=404, detail="Evaluation not found")

        canonical_reviewer = DEFAULT_ACTOR
        review_payload = review_input.model_dump()
        review_payload["reviewer_id"] = canonical_reviewer
        review = Review(**review_payload)
        db.add(review)
        db.flush()
        evaluation.reviewer_status = review_input.decision
        follow_up_run = None
        if review_input.decision == "needs_more" and review_input.additional_analysis_prompt:
            follow_up_run = create_analysis_run_record(
                db,
                job_id=evaluation.job_id,
                resume_ids=[evaluation.resume_id],
                additional_prompt=review_input.additional_analysis_prompt,
                trigger="review_follow_up",
                requested_by=canonical_reviewer,
            )
        services.audit(
            db,
            entity_type="review",
            entity_id=review.id,
            action=review_input.decision,
            actor=canonical_reviewer,
            metadata={"evaluation_id": review_input.evaluation_id, "note": review_input.reviewer_note},
        )
        if follow_up_run:
            services.audit(
                db,
                entity_type="analysis_run",
                entity_id=follow_up_run.id,
                action="created",
                metadata={"job_id": evaluation.job_id, "resume_count": 1, "trigger": "review_follow_up"},
            )
        db.commit()
        db.refresh(review)
        if follow_up_run:
            background_tasks.add_task(analyze_run, services, run_id=follow_up_run.id)
        return review

    @app.put(f"{settings.api_prefix}/reviews/{{review_id}}", response_model=ReviewRead)
    def update_review(review_id: str, payload: ReviewCreate, db: Annotated[Session, Depends(get_db)]) -> Review:
        review = db.get(Review, review_id)
        if not review:
            raise HTTPException(status_code=404, detail="Review not found")
        if payload.evaluation_id != review.evaluation_id:
            raise HTTPException(status_code=400, detail="Review evaluation_id cannot be changed")
        for key, value in payload.model_dump(exclude={"evaluation_id"}).items():
            if key == "reviewer_id":
                value = DEFAULT_ACTOR
            setattr(review, key, value)
        evaluation = db.get(Evaluation, review.evaluation_id)
        if evaluation:
            evaluation.reviewer_status = review.decision
        db.add(
            AuditLog(
                entity_type="review",
                entity_id=review.id,
                action=f"updated:{review.decision}",
                actor=DEFAULT_ACTOR,
                metadata_json={"evaluation_id": review.evaluation_id},
            )
        )
        db.commit()
        db.refresh(review)
        return review

    @app.get(f"{settings.api_prefix}/reviews/audit-log", response_model=list[AuditLogRead])
    def audit_log(db: Annotated[Session, Depends(get_db)]) -> list[AuditLog]:
        return db.scalars(select(AuditLog).order_by(desc(AuditLog.timestamp))).all()

    @app.get(f"{settings.api_prefix}/conversations/", response_model=list[ConversationRead])
    def list_conversations(
        db: Annotated[Session, Depends(get_db)],
        job_id: str | None = None,
        resume_id: str | None = None,
    ) -> list[ConversationRead]:
        query = select(Conversation).order_by(desc(Conversation.updated_at))
        if job_id:
            query = query.where(Conversation.job_id == job_id)
        if resume_id:
            query = query.where(Conversation.resume_id == resume_id)
        conversations = db.scalars(query).all()
        return [serialize_conversation(conversation, include_turns=False) for conversation in conversations]

    @app.post(f"{settings.api_prefix}/conversations/", response_model=ConversationRead)
    def create_conversation(payload: ConversationCreate, db: Annotated[Session, Depends(get_db)]) -> ConversationRead:
        conversation = Conversation(
            title=payload.title or "New conversation",
            job_id=payload.job_id,
            resume_id=payload.resume_id,
            created_by=DEFAULT_ACTOR,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
        return serialize_conversation(conversation, include_turns=True)

    @app.get(f"{settings.api_prefix}/conversations/{{conversation_id}}", response_model=ConversationRead)
    def get_conversation(conversation_id: str, db: Annotated[Session, Depends(get_db)]) -> ConversationRead:
        conversation = db.get(Conversation, conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        # Force turns to load before serialization.
        _ = conversation.turns
        return serialize_conversation(conversation, include_turns=True)

    @app.delete(f"{settings.api_prefix}/conversations/{{conversation_id}}")
    def delete_conversation(conversation_id: str, db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
        conversation = db.get(Conversation, conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        db.delete(conversation)
        db.commit()
        return {"status": "deleted", "id": conversation_id}

    @app.post(f"{settings.api_prefix}/chat/")
    async def chat(payload: ChatRequest, request: Request):
        services: ServiceContainer = request.app.state.services
        history = [item.model_dump() for item in payload.history]

        async def event_stream():
            db = SessionLocal()
            try:
                agent = RecruiterCopilot(services, db)
                async for chunk in agent.stream_response(
                    message=payload.message,
                    history=history,
                    session_id=payload.session_id,
                    conversation_id=payload.conversation_id,
                    selected_job_id=payload.selected_job_id,
                    selected_resume_id=payload.selected_resume_id,
                    operating_mode=payload.operating_mode,
                    playbook_id=payload.playbook_id,
                ):
                    yield f"data: {json.dumps(chunk)}\n\n"
            finally:
                db.close()

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get(f"{settings.api_prefix}/chat/suggestions", response_model=ChatSuggestionResponse)
    def chat_suggestions(
        db: Annotated[Session, Depends(get_db)],
        operating_mode: str = "ask",
        job_id: str | None = None,
        resume_id: str | None = None,
    ) -> ChatSuggestionResponse:
        job = db.get(Job, job_id) if job_id else None
        resume = db.get(Resume, resume_id) if resume_id else None
        return ChatSuggestionResponse(
            suggestions=build_chat_suggestions(
                operating_mode=operating_mode,
                job=job,
                resume=resume,
            ),
            playbooks=build_chat_playbooks(job=job, resume=resume),
        )

    @app.get(f"{settings.api_prefix}/analytics/overview", response_model=AnalyticsOverview)
    def analytics_overview(db: Annotated[Session, Depends(get_db)], job_id: str | None = None) -> AnalyticsOverview:
        resumes = db.scalars(select(Resume)).all()
        jobs = db.scalars(select(Job)).all()
        evaluations = db.scalars(select(Evaluation).where(Evaluation.job_id == job_id)).all() if job_id else db.scalars(select(Evaluation)).all()

        if job_id:
            candidates = db.scalars(
                select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            ).all()
            resume_ids = {candidate.resume_id for candidate in candidates}
            resumes = [resume for resume in resumes if resume.id in resume_ids]
            jobs = [job for job in jobs if job.id == job_id]
            evaluations = latest_evaluations_for_candidates(db, candidates)

        completed = [evaluation for evaluation in evaluations if evaluation.status == "complete" and evaluation.match_score is not None]
        approved = [evaluation for evaluation in completed if evaluation.reviewer_status == "approved"]
        low_conf = [evaluation for evaluation in completed if (evaluation.confidence_score or 0) < 0.6]
        anomalies = [evaluation for evaluation in completed if evaluation.anomalies]

        return AnalyticsOverview(
            total_resumes=len(resumes),
            total_jobs=len(jobs),
            total_evaluations=len(evaluations),
            completed_evaluations=len(completed),
            average_match_score=round(sum(evaluation.match_score or 0 for evaluation in completed) / max(1, len(completed)), 2),
            approval_rate=round(len(approved) / max(1, len(completed)), 2),
            low_confidence_count=len(low_conf),
            anomaly_flag_count=len(anomalies),
        )

    @app.get(f"{settings.api_prefix}/analytics/skills", response_model=list[SkillFrequencyPoint])
    def analytics_skills(db: Annotated[Session, Depends(get_db)], job_id: str | None = None) -> list[SkillFrequencyPoint]:
        counter: Counter[str] = Counter()
        resumes = db.scalars(select(Resume).where(Resume.parse_status == "done")).all()
        if job_id:
            resume_ids = {
                candidate.resume_id
                for candidate in db.scalars(
                    select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
                ).all()
            }
            resumes = [resume for resume in resumes if resume.id in resume_ids]
        for resume in resumes:
            for skill in (resume.parsed_data or {}).get("skills", []):
                counter[normalize_skill(skill)] += 1
        return [SkillFrequencyPoint(skill=skill, frequency=count) for skill, count in counter.most_common(24)]

    @app.get(f"{settings.api_prefix}/analytics/scores/{{job_id}}", response_model=list[ScoreDistributionPoint])
    def analytics_scores(job_id: str, db: Annotated[Session, Depends(get_db)]) -> list[ScoreDistributionPoint]:
        candidates = db.scalars(
            select(JobCandidate).where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
        ).all()
        evaluations = latest_evaluations_for_candidates(db, candidates)
        buckets = Counter()
        for evaluation in evaluations:
            if evaluation.status != "complete" or evaluation.match_score is None:
                continue
            score = int(evaluation.match_score or 0)
            bucket_floor = int(math.floor(score / 10) * 10)
            bucket_label = f"{bucket_floor:02d}-{min(bucket_floor + 9, 100):02d}"
            buckets[bucket_label] += 1
        return [ScoreDistributionPoint(bucket=bucket, count=count) for bucket, count in sorted(buckets.items())]

    return app
app = create_app()
