from __future__ import annotations

import asyncio
import contextlib
import math
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models import ChatMessage, Evaluation, Job, JobCandidate, Resume, Review
from app.pipeline import normalize_skill
from app.services import ServiceContainer


def candidate_name_from_resume(resume: Resume) -> str:
    parsed = resume.parsed_data or {}
    return parsed.get("name") or resume.filename.rsplit(".", 1)[0]


def extract_year_ranges(text: str) -> list[tuple[int, int]]:
    matches = re.findall(r"\b(19\d{2}|20\d{2})\s*(?:-|\u2013|\u2014)\s*(present|current|19\d{2}|20\d{2})\b", text, re.I)
    ranges: list[tuple[int, int]] = []
    current_year = datetime.now(UTC).year
    for start, end in matches:
        start_year = int(start)
        end_year = current_year if end.lower() in {"present", "current"} else int(end)
        ranges.append((start_year, end_year))
    return ranges
    matches = re.findall(r"\b(19\d{2}|20\d{2})\s*[-–]\s*(present|current|19\d{2}|20\d{2})\b", text, re.I)
    ranges: list[tuple[int, int]] = []
    current_year = datetime.now(UTC).year
    for start, end in matches:
        start_year = int(start)
        end_year = current_year if end.lower() in {"present", "current"} else int(end)
        ranges.append((start_year, end_year))
    return ranges


def normalize_match_score(value: Any, fallback: float) -> float:
    parsed: float | None = None
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        cleaned = value.strip().lower().replace("%", "")
        try:
            parsed = float(cleaned)
        except ValueError:
            parsed = None

    if parsed is None:
        return round(fallback, 1)
    if 0 <= parsed <= 1:
        parsed *= 100
    return round(max(0.0, min(100.0, parsed)), 1)


def normalize_confidence(value: Any, fallback: float) -> float:
    parsed: float | None = None
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        cleaned = value.strip().lower().replace("%", "")
        labels = {
            "low": 0.35,
            "medium": 0.6,
            "moderate": 0.6,
            "high": 0.85,
            "very high": 0.95,
        }
        if cleaned in labels:
            parsed = labels[cleaned]
        else:
            try:
                parsed = float(cleaned)
            except ValueError:
                parsed = None

    if parsed is None:
        parsed = fallback
    if parsed > 1:
        parsed /= 100
    return round(max(0.0, min(1.0, parsed)), 2)


def normalize_string_list(value: Any, fallback: list[str]) -> list[str]:
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return items[:8] if items else fallback
    if isinstance(value, str):
        cleaned = value.strip()
        return [cleaned] if cleaned else fallback
    return fallback


def normalize_evidence(value: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return {"highlights": items} if items else fallback
    if isinstance(value, str) and value.strip():
        return {"highlights": [value.strip()]}
    return fallback


def normalize_recommendation(value: Any, fallback: str) -> str:
    if isinstance(value, str):
        normalized = value.strip().lower().replace(" ", "_")
        if normalized in {"strong_yes", "yes", "maybe", "no", "strong_no"}:
            return normalized
    return fallback


def coerce_years_experience(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"(\d+(?:\.\d+)?)", value)
        if match:
            return float(match.group(1))
    return 0.0


def count_metric_mentions(text: str) -> int:
    return len(re.findall(r"\b\d+(?:\.\d+)?%|\b\d+(?:,\d{3})+\b|\$\d+", text))


def score_label(score: float) -> str:
    if score >= 85:
        return "strong"
    if score >= 70:
        return "solid"
    if score >= 55:
        return "mixed"
    return "weak"


def build_hit_citation(hit: dict[str, Any], *, source_type: str, source_id: str) -> dict[str, Any]:
    metadata = hit.get("metadata") or {}
    return {
        "source_type": source_type,
        "source_id": source_id,
        "record_id": hit.get("record_id"),
        "section": metadata.get("section") or metadata.get("fragment") or "general",
        "page_number": metadata.get("page_number"),
        "score": round(float(hit.get("score", 0.0)), 3),
        "excerpt": str(hit.get("text") or "")[:2500],
    }


def normalize_dimension_scores(value: Any, fallback: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        return fallback

    normalized: dict[str, dict[str, Any]] = {}
    for key, default in fallback.items():
        candidate = value.get(key, default)
        if isinstance(candidate, dict):
            score = normalize_match_score(candidate.get("score"), default.get("score", 0))
            summary = str(candidate.get("summary") or default.get("summary") or "")
        else:
            score = normalize_match_score(candidate, default.get("score", 0))
            summary = str(default.get("summary") or "")
        normalized[key] = {"score": score, "label": score_label(score), "summary": summary}
    return normalized


def normalize_claims(value: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return fallback

    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(value[:12]):
        if isinstance(item, str):
            normalized.append(
                {
                    "id": f"claim-{idx + 1}",
                    "category": "strength",
                    "title": item[:120],
                    "summary": item,
                    "confidence": 0.7,
                    "citations": [],
                }
            )
            continue
        if not isinstance(item, dict):
            continue
        normalized.append(
            {
                "id": str(item.get("id") or f"claim-{idx + 1}"),
                "category": str(item.get("category") or "strength"),
                "title": str(item.get("title") or item.get("summary") or f"Claim {idx + 1}")[:120],
                "summary": str(item.get("summary") or item.get("title") or ""),
                "confidence": normalize_confidence(item.get("confidence"), 0.7),
                "citations": item.get("citations") if isinstance(item.get("citations"), list) else [],
            }
        )
    return normalized or fallback


class ResumeAnalysisAgent:
    def __init__(self, services: ServiceContainer, db: Session) -> None:
        self.services = services
        self.db = db

    def search_resume_sections(self, resume_id: str, query: str, section_filter: str = "all") -> list[dict[str, Any]]:
        embedding = self.services.embedder.embed_text(query)
        metadata_filter = None if section_filter == "all" else {"section": section_filter}
        return self.services.vector_store.similarity_search(
            kind="resume",
            owner_id=resume_id,
            query_embedding=embedding,
            top_k=5,
            metadata_filter=metadata_filter,
        )

    def get_structured_profile(self, resume_id: str) -> dict[str, Any]:
        resume = self.db.get(Resume, resume_id)
        return dict(resume.parsed_data or {}) if resume else {}

    def search_job_sections(self, job_id: str, query: str) -> list[dict[str, Any]]:
        embedding = self.services.embedder.embed_text(query)
        return self.services.vector_store.similarity_search(
            kind="job",
            owner_id=job_id,
            query_embedding=embedding,
            top_k=4,
        )

    def calculate_skill_match(self, resume: Resume, job: Job, match_mode: str = "hybrid") -> dict[str, Any]:
        profile_skills = {normalize_skill(skill) for skill in (resume.parsed_data or {}).get("skills", [])}
        required = [normalize_skill(skill) for skill in (job.required_skills or [])]
        preferred = [normalize_skill(skill) for skill in (job.preferred_skills or [])]

        matched: list[str] = []
        partial: list[str] = []
        missing: list[str] = []
        detail: dict[str, str] = {}

        for skill in required:
            if skill in profile_skills:
                matched.append(skill)
                detail[skill] = "matched"
                continue

            search_hits = self.search_resume_sections(resume.id, f"experience with {skill}")
            best_score = search_hits[0]["score"] if search_hits else 0.0
            if match_mode in {"semantic", "hybrid"} and best_score >= 0.72:
                partial.append(skill)
                detail[skill] = "partial"
            else:
                missing.append(skill)
                detail[skill] = "missing"

        preferred_matches = [skill for skill in preferred if skill in profile_skills]
        base = len(required) or 1
        score = (len(matched) + 0.5 * len(partial)) / base
        if preferred:
            score += min(0.15, len(preferred_matches) * 0.05)

        return {
            "score": min(score, 1.0),
            "matched_skills": matched,
            "partial_skills": partial,
            "missing_skills": missing,
            "preferred_matches": preferred_matches,
            "detail": detail,
        }

    def detect_anomalies(self, resume: Resume) -> list[str]:
        anomalies: list[str] = []
        parsed = resume.parsed_data or {}
        raw_text = resume.raw_text or ""

        if not parsed.get("email"):
            anomalies.append("Missing email address")
        if not parsed.get("phone"):
            anomalies.append("Missing phone number")

        ranges = sorted(extract_year_ranges(raw_text), key=lambda item: item[0])
        for previous, current in zip(ranges, ranges[1:], strict=False):
            if current[0] - previous[1] > 2:
                anomalies.append(f"Employment gap detected between {previous[1]} and {current[0]}")

        if ranges:
            for start, end in ranges:
                if start > end:
                    anomalies.append(f"Timeline inconsistency detected: {start}-{end}")

        lower_text = raw_text.lower()
        repetitions = Counter(token for token in re.findall(r"[a-z+#.]+", lower_text) if len(token) > 3)
        stuffed = [token for token, count in repetitions.items() if count > 18 and token in {"python", "aws", "react", "llm"}]
        if stuffed:
            anomalies.append(f"Possible keyword stuffing: {', '.join(stuffed)}")

        return anomalies

    def build_dimension_scores(
        self,
        resume: Resume,
        job: Job,
        *,
        profile: dict[str, Any],
        skill_match: dict[str, Any],
        anomalies: list[str],
        holistic_hits: list[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        years = coerce_years_experience(profile.get("years_experience", 0))
        required_total = max(1, len(job.required_skills or []))
        preferred_total = max(1, len(job.preferred_skills or []))
        avg_hit_score = sum(hit["score"] for hit in holistic_hits[:4]) / max(1, len(holistic_hits[:4]))
        raw_text = resume.raw_text or ""
        leadership_signals = len(re.findall(r"\b(lead|led|manager|managed|mentor|mentored|head|director|owner)\b", raw_text, re.I))
        impact_signals = len(re.findall(r"\b(delivered|shipped|improved|optimized|launched|grew|reduced|scaled)\b", raw_text, re.I))
        metric_mentions = count_metric_mentions(raw_text)
        work_history = profile.get("work_history") or []
        current_role_bonus = 12 if work_history and isinstance(work_history[0], dict) and re.search(
            r"present|current", str(work_history[0].get("date_range") or ""), re.I
        ) else 0

        must_have_score = ((len(skill_match["matched_skills"]) + 0.5 * len(skill_match["partial_skills"])) / required_total) * 100
        preferred_score = (len(skill_match["preferred_matches"]) / preferred_total) * 100 if (job.preferred_skills or []) else 72.0
        recency_score = min(100.0, 50 + current_role_bonus + years * 4 + avg_hit_score * 20)
        leadership_score = min(100.0, 28 + leadership_signals * 12 + years * 2)
        impact_score = min(100.0, 32 + impact_signals * 8 + metric_mentions * 7 + len(profile.get("projects") or []) * 6)
        risk_score = max(0.0, 100 - len(anomalies) * 18 - len(skill_match["missing_skills"]) * 8)
        confidence_score = max(20.0, min(100.0, 40 + avg_hit_score * 32 + len(holistic_hits[:4]) * 7 - len(anomalies) * 6))

        scores = {
            "must_have_fit": {
                "score": round(must_have_score, 1),
                "label": score_label(must_have_score),
                "summary": f"Matched {len(skill_match['matched_skills'])} required skills with {len(skill_match['partial_skills'])} partial matches.",
            },
            "preferred_skill_fit": {
                "score": round(preferred_score, 1),
                "label": score_label(preferred_score),
                "summary": f"Matched {len(skill_match['preferred_matches'])} preferred skills.",
            },
            "recency_relevance": {
                "score": round(recency_score, 1),
                "label": score_label(recency_score),
                "summary": f"Profile shows about {years:.1f} years of relevant experience with recent evidence in retrieved sections.",
            },
            "leadership_scope": {
                "score": round(leadership_score, 1),
                "label": score_label(leadership_score),
                "summary": "Leadership and ownership signals inferred from titles, mentoring language, and scope cues.",
            },
            "delivery_impact": {
                "score": round(impact_score, 1),
                "label": score_label(impact_score),
                "summary": "Impact score balances quantified outcomes, delivery verbs, and project evidence.",
            },
            "risk_flags": {
                "score": round(risk_score, 1),
                "label": score_label(risk_score),
                "summary": "Risk score decreases when anomalies or missing must-have skills accumulate.",
            },
            "confidence_evidence": {
                "score": round(confidence_score, 1),
                "label": score_label(confidence_score),
                "summary": "Confidence reflects semantic evidence strength, coverage, and anomaly load.",
            },
        }
        return scores

    def build_claims(
        self,
        resume: Resume,
        job: Job,
        *,
        skill_match: dict[str, Any],
        anomalies: list[str],
        dimension_scores: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        claims: list[dict[str, Any]] = []

        for skill in skill_match["matched_skills"][:3]:
            hits = self.search_resume_sections(resume.id, f"{job.title} {skill} experience")
            claims.append(
                {
                    "id": f"strength-{skill}",
                    "category": "strength",
                    "title": f"Evidence of {skill}",
                    "summary": f"The resume contains direct evidence for required skill {skill}.",
                    "confidence": 0.85 if hits else 0.7,
                    "citations": [build_hit_citation(hit, source_type="resume", source_id=resume.id) for hit in hits[:2]],
                }
            )

        for skill in skill_match["partial_skills"][:2]:
            hits = self.search_resume_sections(resume.id, f"{job.title} {skill}")
            claims.append(
                {
                    "id": f"partial-{skill}",
                    "category": "gap",
                    "title": f"Partial evidence for {skill}",
                    "summary": f"There is some related evidence for {skill}, but the signal is indirect or incomplete.",
                    "confidence": 0.62,
                    "citations": [build_hit_citation(hit, source_type="resume", source_id=resume.id) for hit in hits[:2]],
                }
            )

        for skill in skill_match["missing_skills"][:3]:
            claims.append(
                {
                    "id": f"missing-{skill}",
                    "category": "gap",
                    "title": f"Missing must-have: {skill}",
                    "summary": f"No strong direct evidence was retrieved for required skill {skill}.",
                    "confidence": 0.55,
                    "citations": [],
                }
            )

        if dimension_scores["leadership_scope"]["score"] >= 70:
            hits = self.search_resume_sections(resume.id, f"{job.title} leadership mentoring managing teams")
            claims.append(
                {
                    "id": "leadership-scope",
                    "category": "strength",
                    "title": "Leadership or ownership indicators",
                    "summary": "The profile shows multiple signs of leadership, ownership, or mentoring scope.",
                    "confidence": 0.78,
                    "citations": [build_hit_citation(hit, source_type="resume", source_id=resume.id) for hit in hits[:2]],
                }
            )

        if dimension_scores["delivery_impact"]["score"] >= 70:
            hits = self.search_resume_sections(resume.id, f"{job.title} delivered improved launched reduced scaled")
            claims.append(
                {
                    "id": "delivery-impact",
                    "category": "strength",
                    "title": "Evidence of measurable delivery",
                    "summary": "The resume includes quantified delivery or impact language relevant to the role.",
                    "confidence": 0.75,
                    "citations": [build_hit_citation(hit, source_type="resume", source_id=resume.id) for hit in hits[:2]],
                }
            )

        for anomaly in anomalies[:3]:
            claims.append(
                {
                    "id": f"risk-{len(claims) + 1}",
                    "category": "risk",
                    "title": "Risk flag",
                    "summary": anomaly,
                    "confidence": 0.72,
                    "citations": [],
                }
            )

        return claims[:12]

    def compare_with_pool(self, resume_id: str, job_id: str, top_n: int = 5) -> dict[str, Any]:
        evaluations = self.db.scalars(
            select(Evaluation)
            .where(Evaluation.job_id == job_id, Evaluation.status == "complete")
            .order_by(desc(Evaluation.match_score))
        ).all()
        ordered_ids = [evaluation.resume_id for evaluation in evaluations]
        rank = ordered_ids.index(resume_id) + 1 if resume_id in ordered_ids else None
        top_candidates = [
            {
                "resume_id": evaluation.resume_id,
                "score": evaluation.match_score,
                "recommendation": evaluation.recommendation,
            }
            for evaluation in evaluations[:top_n]
        ]
        return {"rank": rank, "top_candidates": top_candidates, "pool_size": len(evaluations)}

    def flag_for_review(self, evaluation: Evaluation, reason: str, severity: str) -> None:
        evaluation.reviewer_status = "flagged"
        latest_review = self.db.scalars(
            select(Review)
            .where(Review.evaluation_id == evaluation.id)
            .order_by(desc(Review.decided_at))
        ).first()
        if not latest_review or latest_review.decision != "flagged" or latest_review.reviewer_note != reason:
            review = Review(
                evaluation_id=evaluation.id,
                decision="flagged",
                reviewer_note=reason,
                reviewer_id=f"system:{severity}",
            )
            self.db.add(review)

    async def analyze(self, resume_id: str, job_id: str, additional_prompt: str | None = None) -> Evaluation:
        resume = self.db.get(Resume, resume_id)
        job = self.db.get(Job, job_id)
        if not resume or not job:
            raise ValueError("Resume or job not found")

        evaluation = self.db.scalars(
            select(Evaluation).where(Evaluation.resume_id == resume_id, Evaluation.job_id == job_id)
        ).first()
        if not evaluation:
            evaluation = Evaluation(resume_id=resume_id, job_id=job_id)
            self.db.add(evaluation)

        prior_reviewer_status = evaluation.reviewer_status
        evaluation.status = "processing"
        evaluation.additional_prompt = additional_prompt
        self.db.commit()
        self.db.refresh(evaluation)

        candidate_name = candidate_name_from_resume(resume)
        reasoning_log: list[dict[str, Any]] = []

        async def log(
            event_type: str,
            message: str,
            payload: dict[str, Any] | None = None,
            *,
            persist: bool = True,
        ) -> None:
            if persist:
                entry = {
                    "step": len(reasoning_log) + 1,
                    "type": event_type,
                    "message": message,
                    "payload": payload or {},
                }
                reasoning_log.append(entry)
            await self.services.emit_analysis_event(
                job_id,
                event_type=event_type,
                message=message,
                resume_id=resume_id,
                candidate_name=candidate_name,
                extra={"payload": payload or {}},
            )

        await log("thinking", "Collecting structured candidate profile")
        profile = self.get_structured_profile(resume_id)
        skill_list = profile.get("skills") or []
        years_hint = profile.get("years_experience")
        await log(
            "observation",
            f"Profile ready: ~{years_hint if years_hint is not None else '?'} yrs experience, {len(skill_list)} skills listed, "
            f"{len(profile.get('work_history') or [])} roles in history.",
        )

        await log("tool_call", "Searching resume and job text for role-aligned evidence")
        holistic_hits = self.search_resume_sections(resume_id, job.description_text)
        job_hits = self.search_job_sections(job_id, additional_prompt or job.description_text[:200])
        await log(
            "observation",
            f"Retrieved {len(holistic_hits)} resume passages and {len(job_hits)} job passages above the relevance threshold.",
        )

        await log("tool_call", "Calculating hybrid skill match (required / partial / missing)")
        skill_match = self.calculate_skill_match(resume, job)
        await log(
            "observation",
            f"Skill fit: {len(skill_match['matched_skills'])} required matched, "
            f"{len(skill_match['partial_skills'])} partial, {len(skill_match['missing_skills'])} missing; "
            f"{len(skill_match['preferred_matches'])} preferred skills matched.",
        )

        await log("tool_call", "Detecting anomalies and uncertainty drivers")
        anomalies = self.detect_anomalies(resume)
        await log("observation", f"Signals check: {len(anomalies)} anomaly or risk notes flagged." if anomalies else "Signals check: no major anomalies detected.")

        await log("tool_call", "Scoring recruiter dimensions and building evidence claims")
        dimension_scores = self.build_dimension_scores(
            resume,
            job,
            profile=profile,
            skill_match=skill_match,
            anomalies=anomalies,
            holistic_hits=holistic_hits,
        )
        claims = self.build_claims(
            resume,
            job,
            skill_match=skill_match,
            anomalies=anomalies,
            dimension_scores=dimension_scores,
        )
        await log("observation", f"Dimensions scored across {len(dimension_scores)} categories; {len(claims)} evidence claims drafted.")

        await log("tool_call", "Comparing candidate against existing pool")
        pool = self.compare_with_pool(resume_id, job_id)
        rank_disp = pool.get("rank")
        pool_sz = pool.get("pool_size")
        rank_txt = str(rank_disp) if rank_disp is not None else "—"
        await log(
            "observation",
            f"Pool context: rank {rank_txt} of {pool_sz if pool_sz is not None else '—'} evaluated candidates in this role.",
        )

        evidence = {
            "holistic_hits": [build_hit_citation(hit, source_type="resume", source_id=resume_id) for hit in holistic_hits[:3]],
            "job_hits": [build_hit_citation(hit, source_type="job", source_id=job_id) for hit in job_hits[:3]],
            "matched_skills": skill_match["matched_skills"],
            "partial_skills": skill_match["partial_skills"],
            "missing_skills": skill_match["missing_skills"],
            "pool_rank": pool["rank"],
            "claims": claims[:6],
        }

        payload = {
            "candidate_name": candidate_name,
            "job_title": job.title,
            "job_description": job.description_text,
            "required_skills": job.required_skills or [],
            "preferred_skills": job.preferred_skills or [],
            "years_experience": profile.get("years_experience", 0),
            "profile": profile,
            "skill_match": skill_match,
            "matched_skills": skill_match["matched_skills"] + skill_match["preferred_matches"],
            "missing_skills": skill_match["missing_skills"],
            "strengths": skill_match["matched_skills"] + skill_match["preferred_matches"],
            "gaps": skill_match["missing_skills"],
            "anomalies": anomalies,
            "pool": pool,
            "evidence": evidence,
            "dimension_scores": dimension_scores,
            "claims": claims,
            "additional_prompt": additional_prompt,
        }

        await log(
            "observation",
            "Synthesizing final narrative and scores with the language model (this step usually takes the longest).",
        )

        pulse_messages = [
            "Still drafting the written assessment and match rationale…",
            "Aligning narrative with dimension scores and evidence claims…",
            "Polishing summary, strengths, and gaps for reviewer clarity…",
        ]

        async def synthesis_pulse() -> None:
            i = 0
            try:
                while True:
                    await asyncio.sleep(4.0)
                    await log("thinking", pulse_messages[i % len(pulse_messages)], persist=False)
                    i += 1
            except asyncio.CancelledError:
                return

        pulse_task = asyncio.create_task(synthesis_pulse())
        try:
            final = await asyncio.to_thread(self.services.llm.generate_evaluation, payload)
        finally:
            pulse_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pulse_task

        fallback_score = round(
            (
                dimension_scores["must_have_fit"]["score"] * 0.4
                + dimension_scores["preferred_skill_fit"]["score"] * 0.12
                + dimension_scores["recency_relevance"]["score"] * 0.14
                + dimension_scores["leadership_scope"]["score"] * 0.1
                + dimension_scores["delivery_impact"]["score"] * 0.14
                + dimension_scores["risk_flags"]["score"] * 0.05
                + dimension_scores["confidence_evidence"]["score"] * 0.05
            ),
            1,
        )
        fallback_confidence = max(0.2, min(0.98, dimension_scores["confidence_evidence"]["score"] / 100))

        normalized_strengths = normalize_string_list(final.get("strengths"), (payload.get("strengths") or [])[:5])
        normalized_gaps = normalize_string_list(final.get("gaps"), (payload.get("gaps") or [])[:5])
        normalized_anomalies = normalize_string_list(final.get("anomalies"), anomalies[:5])
        normalized_evidence = normalize_evidence(final.get("evidence"), evidence)
        normalized_dimensions = normalize_dimension_scores(final.get("dimension_scores"), dimension_scores)
        normalized_claims = normalize_claims(final.get("claims"), claims)

        evaluation.match_score = normalize_match_score(final.get("match_score"), fallback_score)
        evaluation.confidence_score = normalize_confidence(final.get("confidence"), fallback_confidence)
        evaluation.recommendation = normalize_recommendation(final.get("recommendation"), "maybe")
        evaluation.skill_match_detail = skill_match["detail"]
        evaluation.experience_summary = str(final.get("summary") or payload.get("candidate_name"))
        evaluation.anomalies = normalized_anomalies
        evaluation.agent_reasoning = reasoning_log
        evaluation.evidence = normalized_evidence
        evaluation.dimension_scores = normalized_dimensions
        evaluation.evidence_claims = normalized_claims
        evaluation.job_snapshot = {
            "job_id": job.id,
            "title": job.title,
            "department": job.department,
            "seniority_level": job.seniority_level,
            "required_skills": job.required_skills or [],
            "preferred_skills": job.preferred_skills or [],
            "version": job.version,
        }
        evaluation.structured_output = {
            **final,
            "match_score": evaluation.match_score,
            "confidence": evaluation.confidence_score,
            "recommendation": evaluation.recommendation,
            "summary": evaluation.experience_summary,
            "strengths": normalized_strengths,
            "gaps": normalized_gaps,
            "anomalies": normalized_anomalies,
            "evidence": normalized_evidence,
            "dimensions": normalized_dimensions,
            "claims": normalized_claims,
            "work_history": profile.get("work_history", []),
            "profile_highlights": profile.get("profile_highlights", []),
            "pool": pool,
        }
        evaluation.status = "complete"

        if prior_reviewer_status in {"approved", "rejected"}:
            evaluation.reviewer_status = prior_reviewer_status
        elif evaluation.confidence_score < 0.6 or dimension_scores["risk_flags"]["score"] < 55:
            self.flag_for_review(evaluation, "Low confidence evaluation", "high")
            await log("warning", "Evaluation flagged for human review due to low confidence")
        elif anomalies:
            self.flag_for_review(evaluation, "; ".join(anomalies[:2]), "medium")
            await log("warning", "Evaluation flagged due to detected anomalies")
        elif prior_reviewer_status == "flagged":
            evaluation.reviewer_status = "flagged"
        else:
            evaluation.reviewer_status = "pending"

        self.services.audit(
            self.db,
            entity_type="evaluation",
            entity_id=evaluation.id,
            action="completed",
            metadata={
                "resume_id": resume_id,
                "job_id": job_id,
                "score": evaluation.match_score,
                "confidence": evaluation.confidence_score,
                "dimension_scores": normalized_dimensions,
            },
        )
        self.db.commit()
        self.db.refresh(evaluation)

        await log("complete", f"Completed evaluation at {evaluation.match_score:.1f}% match")
        return evaluation

    @staticmethod
    def compare_candidates(db: Session, job_id: str, resume_ids: list[str]) -> list[dict[str, Any]]:
        scoped_resume_ids = list(dict.fromkeys(resume_ids))
        if not scoped_resume_ids:
            return []

        active_resume_ids = set(
            db.scalars(
                select(JobCandidate.resume_id).where(
                    JobCandidate.job_id == job_id,
                    JobCandidate.is_active.is_(True),
                    JobCandidate.resume_id.in_(scoped_resume_ids),
                )
            ).all()
        )
        if not active_resume_ids:
            return []

        evaluations = db.scalars(
            select(Evaluation)
            .where(
                Evaluation.job_id == job_id,
                Evaluation.resume_id.in_(active_resume_ids),
                Evaluation.status == "complete",
            )
            .order_by(desc(Evaluation.match_score))
        ).all()
        results: list[dict[str, Any]] = []
        for evaluation in evaluations:
            resume = db.get(Resume, evaluation.resume_id)
            structured = evaluation.structured_output or {}
            results.append(
                {
                    "resume_id": evaluation.resume_id,
                    "candidate_name": candidate_name_from_resume(resume) if resume else evaluation.resume_id,
                    "score": round(evaluation.match_score or 0, 1),
                    "confidence": round(evaluation.confidence_score or 0, 2),
                    "recommendation": evaluation.recommendation or "maybe",
                    "strengths": structured.get("strengths", []),
                    "gaps": structured.get("gaps", []),
                }
            )
        results.sort(
            key=lambda item: (
                item["score"],
                item["confidence"],
                len(item["strengths"]),
                -len(item["gaps"]),
                item["candidate_name"],
            ),
            reverse=True,
        )
        return results


class ChatAgent:
    def __init__(self, services: ServiceContainer, db: Session) -> None:
        self.services = services
        self.db = db

    def _resume_by_name(self, query: str) -> Resume | None:
        resumes = self.db.scalars(select(Resume)).all()
        lowered = query.lower()
        for resume in resumes:
            if candidate_name_from_resume(resume).lower() in lowered:
                return resume
        return None

    def _resolve_job(self, selected_job_id: str | None) -> Job | None:
        if selected_job_id:
            job = self.db.get(Job, selected_job_id)
            if job:
                return job
        return self.db.scalars(select(Job).where(Job.is_active.is_(True)).order_by(desc(Job.updated_at))).first() or self.db.scalars(
            select(Job).order_by(desc(Job.updated_at))
        ).first()

    def _resolve_resume(self, selected_resume_id: str | None, message: str) -> Resume | None:
        if selected_resume_id:
            resume = self.db.get(Resume, selected_resume_id)
            if resume:
                return resume
        return self._resume_by_name(message)

    def _completed_evaluations_for_job(self, job_id: str | None) -> list[Evaluation]:
        if not job_id:
            return []
        return self.db.scalars(
            select(Evaluation)
            .where(
                Evaluation.job_id == job_id,
                Evaluation.status == "complete",
                Evaluation.match_score.is_not(None),
            )
            .order_by(desc(Evaluation.match_score), desc(Evaluation.confidence_score))
        ).all()

    def _evaluation_for_resume(self, resume_id: str, job_id: str | None) -> Evaluation | None:
        if not job_id:
            return None
        return self.db.scalars(
            select(Evaluation)
            .where(
                Evaluation.resume_id == resume_id,
                Evaluation.job_id == job_id,
                Evaluation.status == "complete",
            )
            .order_by(desc(Evaluation.updated_at))
        ).first()

    def _build_search_results(self, filters: dict[str, Any], job: Job | None) -> list[dict[str, Any]]:
        resumes = self.db.scalars(select(Resume).where(Resume.parse_status == "done")).all()
        requested_names = [str(name).lower() for name in (filters.get("names") or []) if name]
        results: list[dict[str, Any]] = []
        for resume in resumes:
            parsed = resume.parsed_data or {}
            skills = {normalize_skill(skill) for skill in parsed.get("skills", [])}
            years = float(parsed.get("years_experience", 0))
            candidate_name = candidate_name_from_resume(resume)
            if filters.get("skills") and not set(filters["skills"]).issubset(skills):
                continue
            min_years = filters.get("min_years_experience")
            if min_years is not None and years < min_years:
                continue
            if requested_names and not any(name in candidate_name.lower() for name in requested_names):
                continue

            evaluation = self._evaluation_for_resume(resume.id, job.id if job else None)
            min_score = filters.get("min_score")
            if min_score is not None and (not evaluation or (evaluation.match_score or 0) < min_score):
                continue

            results.append(
                {
                    "resume": resume,
                    "evaluation": evaluation,
                    "candidate_name": candidate_name,
                    "years": years,
                }
            )

        results.sort(
            key=lambda item: (
                item["evaluation"].match_score if item["evaluation"] and item["evaluation"].match_score is not None else -1,
                item["evaluation"].confidence_score if item["evaluation"] and item["evaluation"].confidence_score is not None else -1,
                item["years"],
                item["candidate_name"],
            ),
            reverse=True,
        )
        return results

    def _approve_above_score(self, threshold: float, job_id: str | None) -> tuple[int, list[dict[str, Any]]]:
        evaluations = self.db.scalars(
            select(Evaluation).where(
                Evaluation.match_score >= threshold,
                Evaluation.status == "complete",
                Evaluation.reviewer_status != "approved",
                Evaluation.job_id == job_id if job_id else True,
            )
        ).all()
        tool_log: list[dict[str, Any]] = []
        for evaluation in evaluations:
            review = Review(
                evaluation_id=evaluation.id,
                decision="approved",
                reviewer_note=f"Bulk approved via chat threshold {threshold}",
                reviewer_id="assistant",
            )
            evaluation.reviewer_status = "approved"
            self.db.add(review)
            tool_log.append({"tool": "approve_threshold", "evaluation_id": evaluation.id})
        self.db.commit()
        return len(evaluations), tool_log

    @staticmethod
    def _is_job_requirements_question(lowered: str) -> bool:
        return any(
            phrase in lowered
            for phrase in [
                "required skills",
                "preferred skills",
                "current role",
                "role requirements",
                "job description",
                "what does this role require",
            ]
        )

    @staticmethod
    def _is_weakness_question(lowered: str) -> bool:
        return any(phrase in lowered for phrase in ["weakness", "weaknesses", "gaps", "top-ranked candidate", "top ranked candidate"])

    def _build_job_requirements_answer(self, job: Job | None) -> str:
        if not job:
            return "No job is currently selected. Select a role first and I can summarize its requirements and candidate fit."
        required = ", ".join(job.required_skills or []) or "No required skills listed."
        preferred = ", ".join(job.preferred_skills or []) or "No preferred skills listed."
        return (
            f"Current role: {job.title}\n"
            f"Department: {job.department or 'General'}\n"
            f"Required skills: {required}\n"
            f"Preferred skills: {preferred}\n"
            f"Job summary: {job.description_text}"
        )

    def _build_weakness_answer(self, job: Job | None, selected_resume: Resume | None) -> str:
        if not job:
            return "I need a selected job to summarize candidate weaknesses."

        evaluation = self._evaluation_for_resume(selected_resume.id, job.id) if selected_resume else None
        if selected_resume and not evaluation:
            return f"{candidate_name_from_resume(selected_resume)} has not been evaluated for {job.title} yet."
        if not evaluation:
            evaluation = next(iter(self._completed_evaluations_for_job(job.id)), None)
        if not evaluation:
            return f"No completed evaluations are available yet for {job.title}."

        resume = self.db.get(Resume, evaluation.resume_id)
        candidate_name = candidate_name_from_resume(resume) if resume else evaluation.resume_id
        gaps = (evaluation.structured_output or {}).get("gaps") or []
        anomalies = evaluation.anomalies or []
        summary = evaluation.experience_summary or "No evaluation summary is available yet."
        return (
            f"Weakness summary for {candidate_name} on {job.title}:\n"
            f"- Key gaps: {', '.join(gaps) if gaps else 'No major gaps recorded.'}\n"
            f"- Risk flags: {', '.join(anomalies) if anomalies else 'No major anomalies recorded.'}\n"
            f"- Evaluation summary: {summary}"
        )

    def _build_compare_answer(self, job: Job | None) -> tuple[str, list[dict[str, Any]]]:
        if not job:
            return "No selected job is available for comparison yet.", []
        evaluations = self._completed_evaluations_for_job(job.id)[:3]
        comparisons = []
        tool_entries: list[dict[str, Any]] = [{"tool": "compare_top_candidates", "job_id": job.id}]
        for evaluation in evaluations:
            resume = self.db.get(Resume, evaluation.resume_id)
            comparisons.append(
                f"- {candidate_name_from_resume(resume)} scored {evaluation.match_score:.1f}% ({evaluation.recommendation or 'maybe'})"
            )
        if not comparisons:
            return f"Not enough completed evaluations are available yet for {job.title}.", tool_entries
        return f"Top candidates for {job.title}:\n" + "\n".join(comparisons), tool_entries

    def _build_resume_evidence_answer(self, resume: Resume, message: str) -> tuple[str, list[dict[str, Any]]]:
        query = message.replace(candidate_name_from_resume(resume), "").strip() or message
        hits = self.services.vector_store.similarity_search(
            kind="resume",
            owner_id=resume.id,
            query_embedding=self.services.embedder.embed_text(query),
            top_k=4,
        )
        tool_log = [{"tool": "resume_rag_search", "resume_id": resume.id, "hits": len(hits)}]
        if not hits:
            return (
                f"I do not have strong supporting evidence snippets for {candidate_name_from_resume(resume)} on that question yet.",
                tool_log,
            )
        answer = (
            f"Evidence for {candidate_name_from_resume(resume)}:\n"
            + "\n".join(f"- [{hit['metadata'].get('section', 'general')}] {hit['text'][:180]}" for hit in hits)
        )
        return answer, tool_log

    def _build_search_answer(self, message: str, job: Job | None) -> tuple[str, list[dict[str, Any]]]:
        filters = self.services.llm.parse_query_filters(message)
        results = self._build_search_results(filters, job)
        tool_log = [{"tool": "parse_query_filters", "filters": filters}, {"tool": "query_database", "result_count": len(results)}]

        if results:
            header = f"Matching candidates for {job.title}:\n" if job else "Matching candidates:\n"
            lines = []
            for item in results[:8]:
                skills = ", ".join(((item["resume"].parsed_data or {}).get("skills") or [])[:5])
                evaluation = item["evaluation"]
                evaluation_suffix = (
                    f" | score {evaluation.match_score:.1f}% | {evaluation.recommendation or 'maybe'}"
                    if evaluation and evaluation.match_score is not None
                    else ""
                )
                lines.append(
                    f"- {item['candidate_name']} ({item['years']} yrs, skills: {skills or 'n/a'}{evaluation_suffix})"
                )
            return header + "\n".join(lines), tool_log

        if job:
            top_evaluations = self._completed_evaluations_for_job(job.id)[:3]
            if top_evaluations:
                lines = []
                for evaluation in top_evaluations:
                    resume = self.db.get(Resume, evaluation.resume_id)
                    lines.append(
                        f"- {candidate_name_from_resume(resume)} ({evaluation.match_score:.1f}% match, {evaluation.recommendation or 'maybe'})"
                    )
                return (
                    f"No candidates matched those exact filters for {job.title}. Closest completed evaluations are:\n" + "\n".join(lines),
                    tool_log,
                )
        return "No candidates matched the requested filters.", tool_log

    async def stream_response(
        self,
        *,
        message: str,
        history: list[dict[str, str]],
        session_id: str | None = None,
        selected_job_id: str | None = None,
        selected_resume_id: str | None = None,
    ):
        session_id = session_id or str(uuid4())
        tool_log: list[dict[str, Any]] = []
        lowered = message.lower()

        job = self._resolve_job(selected_job_id)
        selected_resume = self._resolve_resume(selected_resume_id, message)

        try:
            if lowered.startswith("add a new job description:"):
                description = message.split(":", 1)[1].strip()
                title = description.splitlines()[0][:80] or "New role"
                job = Job(title=title, description_text=description, required_skills=[], preferred_skills=[], is_active=True)
                self.db.add(job)
                self.db.flush()
                self.services.index_job(self.db, job)
                self.db.commit()
                self.db.refresh(job)
                tool_log.append({"tool": "create_job", "job_id": job.id})
                answer = f"Created a new job description titled '{job.title}' with ID {job.id}."
            elif "approve all candidates above" in lowered:
                threshold_match = re.search(r"above\s+(\d+)", lowered)
                threshold = float(threshold_match.group(1)) if threshold_match else 85.0
                count, bulk_log = self._approve_above_score(threshold, job.id if job else None)
                tool_log.extend(bulk_log)
                if job:
                    answer = f"Approved {count} candidates with match scores above {threshold:.0f}% for {job.title}."
                else:
                    answer = f"Approved {count} candidates with match scores above {threshold:.0f}%."
            elif ("compare" in lowered and "candidate" in lowered) or ("compare" in lowered and "top" in lowered):
                answer, compare_log = self._build_compare_answer(job)
                tool_log.extend(compare_log)
            elif self._is_job_requirements_question(lowered):
                tool_log.append({"tool": "job_scope", "job_id": job.id if job else None})
                answer = self._build_job_requirements_answer(job)
            elif self._is_weakness_question(lowered):
                tool_log.append(
                    {
                        "tool": "candidate_weakness_summary",
                        "job_id": job.id if job else None,
                        "resume_id": selected_resume.id if selected_resume else None,
                    }
                )
                answer = self._build_weakness_answer(job, selected_resume)
            elif selected_resume:
                draft_answer, resume_log = self._build_resume_evidence_answer(selected_resume, message)
                tool_log.extend(resume_log)
                answer = self.services.llm.generate_chat_answer(
                    {
                        "user_message": message,
                        "history": history,
                        "job_context": {"job_id": job.id, "title": job.title} if job else None,
                        "selected_resume_id": selected_resume.id,
                        "tool_log": tool_log,
                        "draft_answer": draft_answer,
                    }
                )
            else:
                draft_answer, search_log = self._build_search_answer(message, job)
                tool_log.extend(search_log)
                answer = self.services.llm.generate_chat_answer(
                    {
                        "user_message": message,
                        "history": history,
                        "job_context": {
                            "job_id": job.id,
                            "title": job.title,
                            "required_skills": job.required_skills or [],
                            "preferred_skills": job.preferred_skills or [],
                        }
                        if job
                        else None,
                        "tool_log": tool_log,
                        "draft_answer": draft_answer,
                    }
                )
        except Exception as exc:
            tool_log.append({"tool": "chat_error", "message": str(exc)})
            answer = (
                "I hit an internal error while answering that hiring question. "
                "Please retry, or ask about the selected role, a specific candidate, required skills, or top candidates."
            )

        self.db.add(ChatMessage(session_id=session_id, role="user", content=message, tool_calls_log=[]))
        self.db.add(ChatMessage(session_id=session_id, role="assistant", content=answer, tool_calls_log=tool_log))
        self.db.commit()

        for tool in tool_log:
            yield {"type": "tool_use", "tool": tool}

        chunk_size = 42
        for start in range(0, len(answer), chunk_size):
            await asyncio.sleep(0)
            yield {"type": "text_delta", "text": answer[start : start + chunk_size]}

        yield {"type": "done", "session_id": session_id}
