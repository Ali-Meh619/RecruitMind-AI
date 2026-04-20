from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from app.ai import build_embedding_provider, build_llm_provider
from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import AuditLog, Job, Resume, ResumeChunk
from app.pipeline import (
    build_chunks,
    compute_sha256,
    create_thumbnail,
    detect_sections,
    extract_structured_profile_heuristic,
    extract_text_from_pdf,
)
from app.vector_store import VectorRecord, build_vector_store


class SSEManager:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        event = {"timestamp": datetime.now(UTC).isoformat(), **event}
        for queue in list(self._subscribers.get(channel, [])):
            await queue.put(event)

    async def subscribe(self, channel: str):
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[channel].append(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            if queue in self._subscribers.get(channel, []):
                self._subscribers[channel].remove(queue)


class ServiceContainer:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.embedder = build_embedding_provider(self.settings)
        self.llm = build_llm_provider(self.settings)
        self.vector_store = build_vector_store(self.settings)
        self.sse = SSEManager()
        self.analysis_semaphore = asyncio.Semaphore(self.settings.max_concurrent_analysis)

    def audit(self, db, *, entity_type: str, entity_id: str, action: str, actor: str = "system", metadata: dict[str, Any] | None = None) -> None:
        db.add(
            AuditLog(
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                actor=actor,
                metadata_json=metadata or {},
            )
        )

    def save_uploaded_file(self, destination: Path, content: bytes) -> str:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return compute_sha256(destination)

    @staticmethod
    def _text_token_count(raw_text: str) -> int:
        return len(re.findall(r"\w+", raw_text))

    async def _publish_upload_event(
        self,
        *,
        event_type: str,
        resume_id: str,
        filename: str,
        message: str,
        parse_status: str,
        parse_error: str | None = None,
    ) -> None:
        await self.sse.publish(
            "uploads",
            {
                "type": event_type,
                "resume_id": resume_id,
                "filename": filename,
                "message": message,
                "parse_status": parse_status,
                "parse_error": parse_error,
            },
        )

    async def process_resume(self, resume_id: str) -> None:
        db = SessionLocal()
        try:
            resume = db.get(Resume, resume_id)
            if not resume:
                return

            resume.parse_status = "processing"
            resume.parse_error = None
            db.commit()

            pdf_path = Path(resume.file_path)
            raw_text, pages = extract_text_from_pdf(pdf_path)
            token_count = self._text_token_count(raw_text)
            sections = detect_sections(raw_text)
            thumbnail_target = self.settings.thumbnail_path / f"{resume.id}.png"
            thumbnail = create_thumbnail(pdf_path, thumbnail_target)

            resume.raw_text = raw_text
            resume.thumbnail_path = thumbnail
            resume.parse_error = None

            if token_count < 20:
                resume.parsed_data = {}
                resume.parse_status = "needs_ocr"
                resume.parse_error = "This PDF contains little or no extractable text. It may be scanned or image-based."
                self.audit(
                    db,
                    entity_type="resume",
                    entity_id=resume.id,
                    action="needs_ocr",
                    metadata={"token_count": token_count, "filename": resume.filename},
                )
                db.commit()
                await self._publish_upload_event(
                    event_type="resume_needs_ocr",
                    resume_id=resume.id,
                    filename=resume.filename,
                    message=f"{resume.filename} needs OCR or a text-based PDF export.",
                    parse_status=resume.parse_status,
                    parse_error=resume.parse_error,
                )
                return

            try:
                profile = self.llm.extract_profile(raw_text, sections)
            except Exception:
                profile = extract_structured_profile_heuristic(raw_text, sections)

            resume.parsed_data = profile
            db.commit()

            chunks = build_chunks(sections, pages, profile)

            db.execute(delete(ResumeChunk).where(ResumeChunk.resume_id == resume.id))
            self.vector_store.delete_records(kind="resume", owner_id=resume.id)

            chunk_models = [
                ResumeChunk(
                    resume_id=resume.id,
                    section=chunk.section,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    chunk_kind=chunk.chunk_kind,
                    token_count=chunk.token_count,
                    text=chunk.text,
                    metadata_json=chunk.metadata_json,
                )
                for chunk in chunks
            ]
            db.add_all(chunk_models)

            embeddings = self.embedder.embed_texts([chunk.text for chunk in chunks]) if chunks else []
            vector_records = [
                VectorRecord(
                    record_id=f"resume:{resume.id}:{chunk.chunk_index}",
                    kind="resume",
                    owner_id=resume.id,
                    text=chunk.text,
                    metadata=chunk.metadata_json,
                    embedding=embedding,
                )
                for chunk, embedding in zip(chunks, embeddings, strict=False)
            ]
            if vector_records:
                self.vector_store.upsert_records(vector_records)

            resume.parse_status = "done"
            resume.parse_error = None
            self.audit(
                db,
                entity_type="resume",
                entity_id=resume.id,
                action="parsed",
                metadata={"chunk_count": len(chunks), "candidate_name": profile.get("name")},
            )
            db.commit()
            await self._publish_upload_event(
                event_type="resume_parsed",
                resume_id=resume.id,
                filename=resume.filename,
                message=f"Parsed {resume.filename}",
                parse_status=resume.parse_status,
            )
        except Exception as exc:
            db.rollback()
            resume = db.get(Resume, resume_id)
            if resume:
                resume.parse_status = "failed"
                resume.parse_error = str(exc)
                db.add(resume)
                self.audit(
                    db,
                    entity_type="resume",
                    entity_id=resume_id,
                    action="parse_failed",
                    metadata={"error": str(exc)},
                )
                db.commit()
                await self._publish_upload_event(
                    event_type="resume_failed",
                    resume_id=resume.id,
                    filename=resume.filename,
                    message=f"Failed to process {resume.filename}",
                    parse_status=resume.parse_status,
                    parse_error=resume.parse_error,
                )
        finally:
            db.close()

    def index_job(self, db, job: Job) -> None:
        self.vector_store.delete_records(kind="job", owner_id=job.id)
        texts = [job.description_text]
        metadata = [{"fragment": "full_description", "title": job.title}]
        for idx, skill in enumerate(job.required_skills or []):
            texts.append(f"Required skill: {skill}")
            metadata.append({"fragment": "required_skill", "skill": skill, "index": idx})
        if not texts:
            return
        embeddings = self.embedder.embed_texts(texts)
        records = [
            VectorRecord(
                record_id=f"job:{job.id}:{idx}",
                kind="job",
                owner_id=job.id,
                text=text,
                metadata=record_metadata,
                embedding=embedding,
            )
            for idx, (text, record_metadata, embedding) in enumerate(zip(texts, metadata, embeddings, strict=False))
        ]
        self.vector_store.upsert_records(records)
        job.embedding_id = f"job:{job.id}:0"

    async def emit_analysis_event(
        self,
        job_id: str,
        *,
        event_type: str,
        message: str,
        resume_id: str | None = None,
        candidate_name: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        await self.sse.publish(
            f"analysis:{job_id}",
            {
                "type": event_type,
                "message": message,
                "resume_id": resume_id,
                "candidate_name": candidate_name,
                **(extra or {}),
            },
        )


def build_services(settings: Settings | None = None) -> ServiceContainer:
    return ServiceContainer(settings=settings)
