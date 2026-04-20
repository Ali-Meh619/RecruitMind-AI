from __future__ import annotations

import asyncio
import re
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.agents import (
    build_hit_citation,
    candidate_name_from_resume,
    coerce_years_experience,
)
from app.models import Conversation, ConversationTurn, Evaluation, Job, JobCandidate, Resume, Review
from app.pipeline import normalize_skill
from app.services import ServiceContainer


def truncate(value: str, *, limit: int = 220) -> str:
    if len(value) <= limit:
        return value
    return f"{value[: limit - 1].rstrip()}..."


def _stream_answer_chunks(text: str, *, max_chars: int = 96) -> list[str]:
    """Split assistant text for SSE streaming on word boundaries (natural reading, fewer events than tiny fixed slices)."""
    if not text:
        return []
    chunks: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        j = min(i + max_chars, n)
        if j < n:
            k = text.rfind(" ", i + 8, j)
            if k != -1:
                j = k + 1
        chunks.append(text[i:j])
        i = j
    return chunks


OPERATING_MODES = {"ask", "plan", "run", "monitor"}

PLAYBOOK_LIBRARY: tuple[dict[str, str], ...] = (
    {
        "id": "role_intake",
        "label": "Role intake",
        "description": "Clarify must-haves, scorecard focus, and what evidence the team still needs.",
        "operating_mode": "plan",
        "prompt_template": (
            "Plan a role intake for {job_reference}. Clarify must-haves, preferred signals, "
            "interview focus, and what evidence is still missing."
        ),
    },
    {
        "id": "shortlist_review",
        "label": "Shortlist review",
        "description": "Turn the current pool into a focused shortlist review with evidence and risk checks.",
        "operating_mode": "plan",
        "prompt_template": (
            "Plan a shortlist review for {job_reference}. Show how to separate strong yes, maybe, "
            "and risk follow-up candidates using available evidence."
        ),
    },
    {
        "id": "outreach_draft",
        "label": "Outreach draft",
        "description": "Prepare a recruiter-ready outreach angle grounded in strengths and role fit.",
        "operating_mode": "run",
        "prompt_template": (
            "Draft the best outreach angle for {candidate_reference} for {job_reference}. "
            "Keep it grounded in evidence, fit, and the likely recruiter call-to-action."
        ),
    },
    {
        "id": "interview_debrief",
        "label": "Interview debrief",
        "description": "Synthesize what to confirm next and where the team needs sharper evidence.",
        "operating_mode": "ask",
        "prompt_template": (
            "Summarize the interview debrief focus for {candidate_reference} on {job_reference}. "
            "Call out strengths to confirm, risks to probe, and the clearest follow-up questions."
        ),
    },
    {
        "id": "follow_up_watchlist",
        "label": "Follow-up watchlist",
        "description": "Track stalled candidates, timing risks, and the next follow-up to queue.",
        "operating_mode": "monitor",
        "prompt_template": (
            "Set up a follow-up watchlist for {job_reference}. Identify which candidates or steps "
            "need the next reminder, alert, or digest."
        ),
    },
)


def build_chat_playbooks(*, job: Job | None, resume: Resume | None) -> list[dict[str, str]]:
    job_reference = job.title if job else "your open roles"
    candidate_reference = candidate_name_from_resume(resume) if resume else "a named candidate"
    return [
        {
            "id": playbook["id"],
            "label": playbook["label"],
            "description": playbook["description"],
            "operating_mode": playbook["operating_mode"],
            "prompt": playbook["prompt_template"].format(
                job_reference=job_reference,
                candidate_reference=candidate_reference,
            ),
        }
        for playbook in PLAYBOOK_LIBRARY
    ]


def build_chat_suggestions(*, operating_mode: str, job: Job | None, resume: Resume | None) -> list[str]:
    operating_mode = operating_mode if operating_mode in OPERATING_MODES else "ask"
    job_reference = job.title if job else "any role"
    candidate_reference = candidate_name_from_resume(resume) if resume else "a specific candidate (name them in chat)"

    if operating_mode == "plan":
        return [
            f"Plan the next hiring move for {job_reference}.",
            "Plan a cross-role review of who needs attention first.",
            "Plan what evidence the team still needs before moving candidates forward.",
        ]
    if operating_mode == "run":
        return [
            f"Guide the next recruiter action for {job_reference}.",
            f"Guide next steps for {candidate_reference}.",
            "Guide the next workflow step across roles without losing evidence context.",
        ]
    if operating_mode == "monitor":
        return [
            f"What should I monitor daily for {job_reference}?",
            "Which candidates across roles are most likely to stall next?",
            "What reminders or digests would help me stay ahead this week?",
        ]

    return [
        f"What matters most for {job_reference}?",
        "Compare the strongest candidates across open roles.",
        f"What should I know about {candidate_reference}?",
        "Show me candidates with Python and 5+ years experience.",
    ]


class RecruiterCopilot:
    def __init__(self, services: ServiceContainer, db: Session) -> None:
        self.services = services
        self.db = db

    def _resumes_by_name(self, query: str) -> list[Resume]:
        """Resolve candidates from natural-language query tokens (SQL prefilter + fuzzy scoring)."""
        tokens = [t.lower() for t in re.findall(r"\b\w+\b", query) if len(t) > 2][:12]
        if not tokens:
            return []
        lowered = query.lower()
        conditions = []
        for t in tokens:
            pat = f"%{t}%"
            conditions.append(func.lower(func.json_extract(Resume.parsed_data, "$.name")).like(pat))
            conditions.append(func.lower(Resume.filename).like(pat))
        stmt = (
            select(Resume)
            .where(Resume.parse_status == "done", or_(*conditions))
            .limit(80)
        )
        resumes = list(self.db.scalars(stmt).all())
        if not resumes:
            stmt_fb = (
                select(Resume)
                .where(or_(*[func.lower(Resume.filename).like(f"%{t}%") for t in tokens[:5]]))
                .limit(40)
            )
            resumes = list(self.db.scalars(stmt_fb).all())
        if not resumes:
            return []

        matched = []
        for resume in resumes:
            name = candidate_name_from_resume(resume).lower()
            if not name or name == "unknown candidate":
                continue
            if name in lowered:
                matched.append((resume, 100.0))
                continue
            
            score = 0.0
            parts = [part.strip() for part in name.split() if len(part.strip()) > 2]
            for part in parts:
                if re.search(rf"\b{re.escape(part)}\b", lowered):
                    score += 10.0
            if score > 0:
                matched.append((resume, score))
        
        matched.sort(key=lambda x: x[1], reverse=True)
        return [r for r, s in matched[:4]]

    def _resume_by_name(self, query: str) -> Resume | None:
        resumes = self._resumes_by_name(query)
        return resumes[0] if resumes else None

    def _conversation_title(self, *, job: Job | None, resume: Resume | None, message: str) -> str:
        prefix = job.title if job else "Recruiter copilot"
        if resume:
            prefix = f"{prefix} - {candidate_name_from_resume(resume)}"
        return truncate(f"{prefix}: {message.strip()}", limit=72)

    def _resolve_job(self, selected_job_id: str | None, conversation: Conversation | None) -> Job | None:
        """Resolve role context: explicit request > conversation thread. No implicit 'latest job' fallback."""
        if selected_job_id is not None:
            return self.db.get(Job, selected_job_id)
        if conversation and conversation.job_id:
            job = self.db.get(Job, conversation.job_id)
            if job:
                return job
        return None

    def _resolve_resume(self, selected_resume_id: str | None, conversation: Conversation | None, message: str) -> Resume | None:
        """Resolve candidate: explicit API id > name in message > same-thread follow-up. Never use global UI selection."""
        if selected_resume_id is not None:
            return self.db.get(Resume, selected_resume_id)
        from_message = self._resume_by_name(message)
        if from_message:
            return from_message
        if conversation and conversation.resume_id:
            resume = self.db.get(Resume, conversation.resume_id)
            if resume:
                return resume
        return None

    def _active_jobs_catalog(self, *, limit: int = 20) -> list[dict[str, Any]]:
        jobs = list(
            self.db.scalars(select(Job).where(Job.is_active.is_(True)).order_by(desc(Job.updated_at)).limit(limit)).all()
        )
        catalog: list[dict[str, Any]] = []
        for job in jobs:
            count = (
                self.db.scalar(
                    select(func.count())
                    .select_from(JobCandidate)
                    .where(JobCandidate.job_id == job.id, JobCandidate.is_active.is_(True))
                )
                or 0
            )
            catalog.append(
                {
                    "job_id": job.id,
                    "title": job.title,
                    "department": job.department,
                    "active_candidates": int(count),
                }
            )
        return catalog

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
            .order_by(desc(Evaluation.match_score), desc(Evaluation.confidence_score), desc(Evaluation.updated_at))
        ).all()

    def _evaluation_for_resume(self, resume_id: str, job_id: str | None) -> Evaluation | None:
        if not job_id:
            return None
        return self.db.scalars(
            select(Evaluation)
            .where(Evaluation.resume_id == resume_id, Evaluation.job_id == job_id, Evaluation.status == "complete")
            .order_by(desc(Evaluation.updated_at))
        ).first()

    def _job_candidates(self, job_id: str | None) -> list[JobCandidate]:
        if not job_id:
            return []
        return self.db.scalars(
            select(JobCandidate)
            .where(JobCandidate.job_id == job_id, JobCandidate.is_active.is_(True))
            .order_by(desc(JobCandidate.updated_at), desc(JobCandidate.created_at))
        ).all()

    def _job_candidate_record(self, job_id: str | None, resume_id: str | None) -> JobCandidate | None:
        if not job_id or not resume_id:
            return None
        return self.db.scalars(
            select(JobCandidate)
            .where(
                JobCandidate.job_id == job_id,
                JobCandidate.resume_id == resume_id,
                JobCandidate.is_active.is_(True),
            )
            .order_by(desc(JobCandidate.updated_at), desc(JobCandidate.created_at))
        ).first()

    def _recent_history(self, conversation_id: str | None) -> list[dict[str, str]]:
        if not conversation_id:
            return []
        turns = self.db.scalars(
            select(ConversationTurn).where(ConversationTurn.conversation_id == conversation_id).order_by(ConversationTurn.created_at)
        ).all()
        return [{"role": turn.role, "content": turn.content} for turn in turns[-12:]]

    def _build_context_layers(
        self,
        *,
        job: Job | None,
        resume: Resume | None,
        previous_turns: list[dict[str, str]],
        operating_mode: str,
        playbook_id: str | None,
    ) -> dict[str, Any]:
        evaluation = self._evaluation_for_resume(resume.id, job.id if job else None) if resume else None
        candidate_record = self._job_candidate_record(job.id if job else None, resume.id if resume else None) if resume else None
        structured = evaluation.structured_output or {} if evaluation else {}
        playbook = next((item for item in build_chat_playbooks(job=job, resume=resume) if item["id"] == playbook_id), None)
        recent_user_turns = [turn["content"] for turn in previous_turns if turn["role"] == "user"][-3:]
        recent_assistant_turns = [truncate(turn["content"], limit=160) for turn in previous_turns if turn["role"] == "assistant"][-2:]

        return {
            "recruiter_preferences": {
                "voice": "professional, concise, evidence-backed",
                "operating_mode": operating_mode,
                "playbook_id": playbook_id,
                "playbook_label": playbook["label"] if playbook else None,
            },
            "workspace_catalog": None
            if job
            else {
                "open_roles": self._active_jobs_catalog(),
                "note": (
                    "No single role is pinned. You may answer using the full workspace; "
                    "name a role or candidate when the user wants specificity."
                ),
            },
            "job_scope": (
                {
                    "job_id": job.id,
                    "title": job.title,
                    "department": job.department,
                    "required_skills": job.required_skills or [],
                    "preferred_skills": job.preferred_skills or [],
                    "description_excerpt": truncate(job.description_text or "", limit=260),
                    "active_candidate_count": len(self._job_candidates(job.id)),
                }
                if job
                else None
            ),
            "candidate_scope": (
                {
                    "resume_id": resume.id,
                    "candidate_name": candidate_name_from_resume(resume),
                    "stage": candidate_record.stage if candidate_record else None,
                    "note": candidate_record.note if candidate_record else None,
                    "summary": (resume.parsed_data or {}).get("summary"),
                    "match_score": evaluation.match_score if evaluation else None,
                    "recommendation": evaluation.recommendation if evaluation else None,
                    "strengths": (structured.get("strengths") or [])[:4],
                    "gaps": (structured.get("gaps") or [])[:4],
                    "risks": (evaluation.anomalies or [])[:4] if evaluation else [],
                }
                if resume
                else None
            ),
            "session_scratchpad": {
                "recent_user_turns": recent_user_turns,
                "recent_assistant_turns": recent_assistant_turns,
                "conversation_turn_count": len(previous_turns),
            },
        }

    def _search_job_hits(self, job: Job, query: str) -> list[dict[str, Any]]:
        embedding = self.services.embedder.embed_text(query)
        return self.services.vector_store.similarity_search(kind="job", owner_id=job.id, query_embedding=embedding, top_k=4)

    def _search_resume_hits(self, resume: Resume, query: str) -> list[dict[str, Any]]:
        embedding = self.services.embedder.embed_text(query)
        return self.services.vector_store.similarity_search(kind="resume", owner_id=resume.id, query_embedding=embedding, top_k=8)

    def _citations_from_claims(self, evaluation: Evaluation | None) -> list[dict[str, Any]]:
        if not evaluation:
            return []
        claims = evaluation.evidence_claims or (evaluation.structured_output or {}).get("claims") or []
        citations: list[dict[str, Any]] = []
        for claim in claims[:6]:
            for citation in (claim.get("citations") if isinstance(claim, dict) else []) or []:
                citations.append(citation)
        return citations[:6]

    def _job_summary(self, job: Job) -> str:
        required = ", ".join(job.required_skills or []) or "No required skills listed."
        preferred = ", ".join(job.preferred_skills or []) or "No preferred skills listed."
        return (
            f"Role: {job.title}\n"
            f"Department: {job.department or 'General'}\n"
            f"Required skills: {required}\n"
            f"Preferred skills: {preferred}\n"
            f"Description: {truncate(job.description_text, limit=320)}"
        )

    def _is_general_question(self, lowered: str) -> bool:
        recruiting_terms = [
            "resume",
            "candidate",
            "job",
            "role",
            "skill",
            "hire",
            "screen",
            "review",
            "interview",
            "evaluation",
            "applicant",
            "recruit",
            "offer",
            "pipeline",
            "recruiter",
            "workflow",
            "shortlist",
            "outreach",
            "follow up",
            "follow-up",
            "digest",
            "monitor",
            "screening",
            "scorecard",
            "approval",
            "flagged",
        ]
        return not any(term in lowered for term in recruiting_terms)

    def _normalized_message(self, lowered: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", " ", lowered)).strip()

    def _is_smalltalk(self, lowered: str) -> bool:
        normalized = self._normalized_message(lowered)
        if not normalized:
            return False
        smalltalk_phrases = {
            "hi",
            "hello",
            "hey",
            "hey there",
            "hello there",
            "good morning",
            "good afternoon",
            "good evening",
            "thanks",
            "thank you",
            "thank you very much",
            "thx",
            "how are you",
            "who are you",
            "what can you do",
            "help",
        }
        return normalized in smalltalk_phrases

    def _is_general_knowledge_prompt(self, lowered: str) -> bool:
        normalized = self._normalized_message(lowered)
        if not normalized or not self._is_general_question(lowered):
            return False
        starters = (
            "what is ",
            "what s ",
            "who is ",
            "who s ",
            "why is ",
            "why are ",
            "how does ",
            "how do ",
            "explain ",
            "define ",
            "tell me about ",
            "give me an overview of ",
        )
        return normalized.startswith(starters)

    def _is_workflow_guidance_request(self, lowered: str) -> bool:
        workflow_phrases = (
            "what should i do next",
            "what do i do next",
            "next step",
            "next steps",
            "what matters most",
            "what should i monitor",
            "monitor daily",
            "what should i watch",
            "what reminders",
            "what digest",
            "give me a plan",
            "plan the next steps",
            "how should i proceed",
        )
        return any(phrase in lowered for phrase in workflow_phrases)

    def _is_candidate_search_request(self, lowered: str) -> bool:
        keyword_phrases = (
            "show me candidates",
            "show candidates",
            "find candidates",
            "find resumes",
            "search candidates",
            "search resumes",
            "list candidates",
            "list resumes",
            "which candidates",
            "who matches",
            "matching candidates",
            "top candidates",
            "best candidates",
            "candidates with",
            "applicants with",
            "resumes with",
        )
        if any(phrase in lowered for phrase in keyword_phrases):
            return True
        has_filter_hint = bool(re.search(r"\b\d+\+?\s*years\b", lowered) or re.search(r"\babove\s+\d+\b", lowered))
        has_search_verb = any(term in lowered for term in ("show me", "find", "search", "list", "which", "who"))
        has_target = any(term in lowered for term in ("candidate", "candidates", "applicant", "applicants", "resume", "resumes", "match", "matches", "matching"))
        return has_filter_hint or (has_search_verb and has_target)

    def _smalltalk_draft(self, message: str, *, job: Job | None, resume: Resume | None) -> str:
        normalized = self._normalized_message(message.lower())
        if normalized in {"thanks", "thank you", "thank you very much", "thx"}:
            return "You're welcome. I can keep going on any role, candidate, or hiring workflow whenever you're ready."
        if normalized == "how are you":
            return "I'm ready to help. Ask about any role, candidate evidence, comparisons, or the next hiring step."
        if normalized == "who are you":
            return (
                "I'm RecruitMind Copilot. I can help with role requirements, candidate evidence, comparisons across roles, "
                "and next-step hiring decisions."
            )
        if normalized in {"what can you do", "help"}:
            return (
                "I can help with role requirements, candidate summaries, comparisons, review decisions, outreach angles, "
                "and the next hiring step across your workspace."
            )

        scope_parts: list[str] = []
        if job:
            scope_parts.append(f"role: {job.title}")
        if resume:
            scope_parts.append(f"candidate: {candidate_name_from_resume(resume)}")
        scope_suffix = f" Current scope: {', '.join(scope_parts)}." if scope_parts else ""
        return (
            "Hello. I can help with role requirements, candidate evidence, comparisons, and next-step hiring decisions."
            f"{scope_suffix}"
        )

    def _approve_above_score(self, threshold: float, job_id: str | None) -> tuple[int, list[dict[str, Any]]]:
        if not job_id:
            return 0, []
        evaluations = self.db.scalars(
            select(Evaluation).where(
                Evaluation.job_id == job_id,
                Evaluation.status == "complete",
                Evaluation.match_score >= threshold,
                Evaluation.reviewer_status != "approved",
            )
        ).all()
        tool_log: list[dict[str, Any]] = []
        for evaluation in evaluations:
            self.db.add(
                Review(
                    evaluation_id=evaluation.id,
                    decision="approved",
                    reviewer_note=f"Confirmed in copilot above {threshold:.0f}%",
                    reviewer_id="assistant",
                )
            )
            evaluation.reviewer_status = "approved"
            tool_log.append({"tool": "approve_threshold", "evaluation_id": evaluation.id, "threshold": threshold})
        self.db.commit()
        return len(evaluations), tool_log

    def _candidate_records_for_search(self, job: Job | None) -> list[tuple[Resume, Evaluation | None]]:
        if job:
            records: list[tuple[Resume, Evaluation | None]] = []
            for job_candidate in self._job_candidates(job.id):
                resume = self.db.get(Resume, job_candidate.resume_id)
                if not resume or resume.parse_status != "done":
                    continue
                records.append((resume, self._evaluation_for_resume(resume.id, job.id)))
            return records

        resumes = self.db.scalars(select(Resume).where(Resume.parse_status == "done")).all()
        return [(resume, None) for resume in resumes]

    def _build_job_requirements_answer(self, job: Job | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        if not job:
            return (
                "No role is selected yet. Pick a role and I can summarize the requirements, current candidate pool, and evidence-backed fit.",
                [],
                [{"tool": "job_scope", "job_id": None}],
            )
        hits = self._search_job_hits(job, f"{job.title} role requirements")
        citations = [build_hit_citation(hit, source_type="job", source_id=job.id) for hit in hits[:3]]
        answer = self._job_summary(job)
        return answer, citations, [{"tool": "job_requirements", "job_id": job.id, "citations": len(citations)}]

    def _build_compare_answer(self, message: str, job: Job | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        if not job:
            return "No selected role is available for comparison yet.", [], []
        
        evaluations = self._completed_evaluations_for_job(job.id)[:4]
        if not evaluations:
            return f"No completed evaluations are available yet for {job.title}.", [], []
            
        explicit_resumes = self._resumes_by_name(message)
        lines = []
        citations: list[dict[str, Any]] = []
        
        for r in explicit_resumes:
            r_hits = self._search_resume_hits(r, message)
            if r_hits:
                r_name = candidate_name_from_resume(r)
                lines.append(f"\nContext for {r_name} related to query:")
                for hit in r_hits[:3]:
                    lines.append(f"- {hit.get('text', '')[:200]}...")
                citations.extend([build_hit_citation(hit, source_type="resume", source_id=r.id) for hit in r_hits[:3]])
                
        lines.append(f"\nTop candidates for {job.title}:")
        
        for evaluation in evaluations:
            resume = self.db.get(Resume, evaluation.resume_id)
            name = candidate_name_from_resume(resume) if resume else evaluation.resume_id
            lines.append(
                f"- {name}: {evaluation.match_score:.1f}% match, {evaluation.recommendation or 'maybe'}, "
                f"{truncate(evaluation.experience_summary or 'No summary yet.', limit=120)}"
            )
            citations.extend(self._citations_from_claims(evaluation)[:1])
            
        return (
            "\n".join(lines).strip(),
            citations[:6],
            [{"tool": "compare_top_candidates", "job_id": job.id, "count": len(evaluations)}],
        )

    def _build_candidate_answer(
        self,
        *,
        job: Job | None,
        resume: Resume,
        message: str,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        evaluation = self._evaluation_for_resume(resume.id, job.id if job else None)
        resume_hits = self._search_resume_hits(resume, message)
        citations = [build_hit_citation(hit, source_type="resume", source_id=resume.id) for hit in resume_hits[:5]]
        citations.extend(self._citations_from_claims(evaluation))
        name = candidate_name_from_resume(resume)
        tool_log = [
            {"tool": "resume_rag_search", "resume_id": resume.id, "hits": len(resume_hits)},
            {"tool": "candidate_context", "resume_id": resume.id, "job_id": job.id if job else None},
        ]

        parsed = resume.parsed_data or {}
        if evaluation:
            structured = evaluation.structured_output or {}
            strengths = ", ".join((structured.get("strengths") or [])[:4]) or "No strengths recorded."
            gaps = ", ".join((structured.get("gaps") or [])[:4]) or "No major gaps recorded."
            risks = ", ".join((evaluation.anomalies or [])[:3]) or "No major risks recorded."
            answer = (
                f"{name} for {job.title if job else 'the current scope'}:\n"
                f"- Match score: {evaluation.match_score:.1f}%\n"
                f"- Recommendation: {evaluation.recommendation or 'maybe'}\n"
                f"- Summary: {evaluation.experience_summary or 'No evaluation summary yet.'}\n"
                f"- Strengths: {strengths}\n"
                f"- Gaps: {gaps}\n"
                f"- Risks: {risks}\n"
                f"(For specific facts like work history, education, or skills, rely strictly on the provided evidence citations.)"
            )
        elif job:
            answer = (
                f"{name} is in the role context, but there is no completed evaluation for {job.title} yet.\n"
                f"(For specific facts like work history, education, or skills, rely strictly on the provided evidence citations.)"
            )
        else:
            years = coerce_years_experience(parsed.get("years_experience", 0))
            answer = (
                f"{name} profile summary:\n"
                f"- Location: {parsed.get('location') or 'Unknown'}\n"
                f"- Years experience: {years:.1f}\n"
                f"- Summary: {parsed.get('summary') or 'No summary available.'}\n"
                f"(For specific facts like work history, education, or skills, rely strictly on the provided evidence citations.)"
            )

        return answer, citations[:12], tool_log

    def _build_weakness_answer(self, job: Job | None, selected_resume: Resume | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        if not job:
            return "I need a selected role to summarize candidate gaps and risks.", [], []

        evaluation = self._evaluation_for_resume(selected_resume.id, job.id) if selected_resume else None
        if selected_resume and not evaluation:
            return f"{candidate_name_from_resume(selected_resume)} has not been evaluated for {job.title} yet.", [], []
        if not evaluation:
            evaluation = next(iter(self._completed_evaluations_for_job(job.id)), None)
        if not evaluation:
            return f"No completed evaluations are available yet for {job.title}.", [], []

        resume = self.db.get(Resume, evaluation.resume_id)
        candidate_name = candidate_name_from_resume(resume) if resume else evaluation.resume_id
        structured = evaluation.structured_output or {}
        gaps = ", ".join((structured.get("gaps") or [])[:5]) or "No major gaps recorded."
        risks = ", ".join((evaluation.anomalies or [])[:5]) or "No major risk flags recorded."
        answer = (
            f"Weakness summary for {candidate_name} on {job.title}:\n"
            f"- Key gaps: {gaps}\n"
            f"- Risk flags: {risks}\n"
            f"- Evaluation summary: {evaluation.experience_summary or 'No summary recorded.'}"
        )
        return answer, self._citations_from_claims(evaluation)[:6], [{"tool": "candidate_weakness_summary", "job_id": job.id, "resume_id": evaluation.resume_id}]

    def _build_search_answer(self, message: str, job: Job | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        lowered = message.lower()
        if "all role" in lowered or "all job" in lowered or "any role" in lowered or "any job" in lowered:
            job = None

        filters = self.services.llm.parse_query_filters(message)
        requested_names = [str(name).lower() for name in (filters.get("names") or []) if name]
        normalized_skills = [normalize_skill(skill) for skill in (filters.get("skills") or []) if skill]
        tool_log = [{"tool": "parse_query_filters", "filters": filters}]

        matches: list[tuple[Resume, Evaluation | None]] = []
        for resume, evaluation in self._candidate_records_for_search(job):
            parsed = resume.parsed_data or {}
            candidate_name = candidate_name_from_resume(resume)
            skills = {normalize_skill(skill) for skill in parsed.get("skills", [])}
            years = coerce_years_experience(parsed.get("years_experience", 0))
            if normalized_skills and not set(normalized_skills).issubset(skills):
                continue
            min_years = filters.get("min_years_experience")
            if min_years is not None and years < float(min_years):
                continue
            min_score = filters.get("min_score")
            if min_score is not None and (not evaluation or (evaluation.match_score or 0) < float(min_score)):
                continue
            if requested_names and not any(name in candidate_name.lower() for name in requested_names):
                continue
            matches.append((resume, evaluation))

        matches.sort(
            key=lambda item: (
                item[1].match_score if item[1] and item[1].match_score is not None else -1,
                item[1].confidence_score if item[1] and item[1].confidence_score is not None else -1,
                coerce_years_experience((item[0].parsed_data or {}).get("years_experience", 0)),
                candidate_name_from_resume(item[0]),
            ),
            reverse=True,
        )
        tool_log.append({"tool": "query_database", "result_count": len(matches)})
        tool_log.append({"tool": "candidate_search", "filters": filters, "count": len(matches)})

        citations: list[dict[str, Any]] = []
        if matches:
            lines = []
            for resume, evaluation in matches[:8]:
                parsed = resume.parsed_data or {}
                name = candidate_name_from_resume(resume)
                skills = ", ".join(parsed.get("skills", [])[:5]) or "n/a"
                years = coerce_years_experience(parsed.get("years_experience", 0))
                score_suffix = (
                    f" | {evaluation.match_score:.1f}% match | {evaluation.recommendation or 'maybe'}"
                    if evaluation and evaluation.match_score is not None
                    else ""
                )
                lines.append(f"- {name} ({years:.1f} yrs, skills: {skills}{score_suffix})")
                if evaluation:
                    citations.extend(self._citations_from_claims(evaluation)[:1])

            scope_label = job.title if job else "the current library"
            return (
                f"Matching candidates for {scope_label}:\n" + "\n".join(lines),
                citations[:6],
                tool_log,
            )

        scope_label = job.title if job else "the current library"
        return (
            f"No candidates matched those filters in {scope_label}.",
            [],
            tool_log,
        )

    def _general_mode_draft(self, message: str) -> str:
        if "interview" in message.lower():
            return (
                "For interview planning, focus on role-critical scenarios, calibration rubrics, and the evidence you want "
                "to gather instead of generic trivia."
            )
        if "job description" in message.lower():
            return (
                "A strong job description should clarify must-haves, success metrics, reporting line, team context, "
                "and what differentiates excellent candidates from acceptable ones."
            )
        return (
            "I can help with broader recruiting questions, but this one sits outside the grounded evidence in the workspace. "
            "Ask about a specific role, candidate name, or comparison so I can ground the answer in your data."
        )

    def _build_mode_guidance_answer(
        self,
        *,
        job: Job | None,
        resume: Resume | None,
        operating_mode: str,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        scope_label = job.title if job else "the current hiring workspace"
        candidate_label = candidate_name_from_resume(resume) if resume else "the current shortlist"
        citations: list[dict[str, Any]] = []
        tool_log: list[dict[str, Any]] = [{"tool": "job_scope", "job_id": job.id if job else None}]

        if resume and job:
            evaluation = self._evaluation_for_resume(resume.id, job.id)
            citations.extend(self._citations_from_claims(evaluation))
            tool_log.append({"tool": "candidate_context", "resume_id": resume.id, "job_id": job.id})

        if operating_mode == "plan":
            answer = (
                f"Plan for {scope_label}:\n"
                f"- Start with the next decision that matters most for {candidate_label if resume else 'the role pipeline'}.\n"
                f"- Confirm which evidence is still missing before moving anyone forward.\n"
                f"- Separate strong yes, maybe, and risk follow-up candidates so the next review is bounded.\n"
                f"- End with the single highest-leverage recruiter action to take next."
            )
        elif operating_mode == "run":
            answer = (
                f"Execution guide for {scope_label}:\n"
                f"- Anchor the next action in the active role requirements and candidate evidence.\n"
                f"- Move {candidate_label if resume else 'the highest-priority candidate'} only after confirming the strongest supporting proof.\n"
                f"- Capture any blocker, missing signal, or follow-up immediately so the workflow does not stall.\n"
                f"- Finish by deciding whether the next step belongs in review, outreach, or another analysis pass."
            )
        elif operating_mode == "monitor":
            answer = (
                f"Monitor checklist for {scope_label}:\n"
                f"- Watch for flagged or low-confidence candidates that need reviewer attention.\n"
                f"- Track stalled stages, fresh high-match applicants, and any missing required-skill coverage.\n"
                f"- Refresh the current digest before taking action if the pipeline has changed recently.\n"
                f"- Queue one follow-up reminder for the most at-risk candidate or workflow step."
            )
        else:
            answer = (
                f"Current workspace focus for {scope_label}:\n"
                f"- Ground the answer in the selected role requirements and available candidate evidence.\n"
                f"- Prioritize the strongest candidate signals, biggest gaps, and the clearest next review action.\n"
                f"- Keep the answer scoped to {candidate_label if resume else 'the current role pool'} rather than generic recruiting advice."
            )

        return answer, citations[:8], tool_log

    def _ensure_conversation(
        self,
        *,
        conversation_id: str | None,
        session_id: str | None,
        job: Job | None,
        resume: Resume | None,
        seed_message: str,
    ) -> Conversation:
        lookup_id = conversation_id or session_id
        conversation = self.db.get(Conversation, lookup_id) if lookup_id else None
        if conversation:
            if job and conversation.job_id != job.id:
                conversation.job_id = job.id
            if resume and conversation.resume_id != resume.id:
                conversation.resume_id = resume.id
            self.db.commit()
            self.db.refresh(conversation)
            return conversation

        conversation = Conversation(
            id=lookup_id or str(uuid4()),
            title=self._conversation_title(job=job, resume=resume, message=seed_message),
            job_id=job.id if job else None,
            resume_id=resume.id if resume else None,
            created_by="human_reviewer",
        )
        self.db.add(conversation)
        self.db.commit()
        self.db.refresh(conversation)
        return conversation

    async def stream_response(
        self,
        *,
        message: str,
        history: list[dict[str, str]],
        session_id: str | None = None,
        conversation_id: str | None = None,
        selected_job_id: str | None = None,
        selected_resume_id: str | None = None,
        operating_mode: str = "ask",
        playbook_id: str | None = None,
    ):
        conversation = self.db.get(Conversation, conversation_id or session_id) if (conversation_id or session_id) else None
        job = self._resolve_job(selected_job_id, conversation)
        resume = self._resolve_resume(selected_resume_id, conversation, message)
        conversation = self._ensure_conversation(
            conversation_id=conversation_id,
            session_id=session_id,
            job=job,
            resume=resume,
            seed_message=message,
        )

        tool_log: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        answer_mode = "recruiting"
        response_style = "grounded_answer"
        should_polish = False
        operating_mode = operating_mode if operating_mode in OPERATING_MODES else "ask"
        lowered = message.lower().strip()
        name_parts = candidate_name_from_resume(resume).lower().split() if resume else []
        resume_explicitly_requested = bool(
            resume and any(re.search(rf"\b{re.escape(part)}\b", lowered) for part in name_parts if len(part) > 2)
        )
        previous_turns = self._recent_history(conversation.id)
        if not previous_turns and history:
            previous_turns = history[-12:]
        context_layers = self._build_context_layers(
            job=job,
            resume=resume,
            previous_turns=previous_turns,
            operating_mode=operating_mode,
            playbook_id=playbook_id,
        )
        if playbook_id:
            tool_log.append({"tool": "playbook", "playbook_id": playbook_id, "operating_mode": operating_mode})

        try:
            confirm_match = re.search(r"confirm approve(?: all candidates)? above\s+(\d+)", lowered)
            approve_match = re.search(r"approve(?: all candidates)? above\s+(\d+)", lowered)
            if confirm_match:
                threshold = float(confirm_match.group(1))
                count, confirm_log = self._approve_above_score(threshold, job.id if job else None)
                tool_log.extend(confirm_log)
                answer = (
                    f"Confirmed. Approved {count} candidates above {threshold:.0f}% for {job.title}."
                    if job
                    else f"Confirmed. Approved {count} candidates above {threshold:.0f}%."
                )
            elif approve_match:
                threshold = float(approve_match.group(1))
                eligible = [
                    evaluation
                    for evaluation in self._completed_evaluations_for_job(job.id if job else None)
                    if (evaluation.match_score or 0) >= threshold and evaluation.reviewer_status != "approved"
                ]
                tool_log.append({"tool": "approval_preview", "threshold": threshold, "eligible": len(eligible)})
                answer = (
                    f"I can approve {len(eligible)} candidates above {threshold:.0f}% for {job.title}. "
                    f"Reply `confirm approve above {int(threshold)}` to apply it."
                    if job
                    else f"I can approve {len(eligible)} candidates above {threshold:.0f}%. Reply `confirm approve above {int(threshold)}` to apply it."
                )
            elif re.search(r'\bcompare\b', lowered):
                answer, citations, branch_log = self._build_compare_answer(message, job)
                should_polish = True
                tool_log.extend(branch_log)
            elif self._is_smalltalk(lowered):
                answer_mode = "general"
                answer = self._smalltalk_draft(message, job=job, resume=resume)
                should_polish = True
                tool_log.append(
                    {
                        "tool": "general_mode",
                        "reason": "smalltalk",
                    }
                )
            elif any(phrase in lowered for phrase in ["required skills", "preferred skills", "job description", "role requirements", "current role"]):
                answer, citations, branch_log = self._build_job_requirements_answer(job)
                should_polish = True
                tool_log.extend(branch_log)
            elif any(phrase in lowered for phrase in ["weakness", "weaknesses", "gaps", "top-ranked candidate", "top ranked candidate"]):
                answer, citations, branch_log = self._build_weakness_answer(job, resume)
                should_polish = True
                tool_log.extend(branch_log)
            elif self._is_workflow_guidance_request(lowered):
                answer, citations, branch_log = self._build_mode_guidance_answer(
                    job=job,
                    resume=resume,
                    operating_mode=operating_mode,
                )
                response_style = "workflow_guidance"
                should_polish = True
                tool_log.extend(branch_log)
            elif self._is_general_question(lowered):
                answer_mode = "general"
                answer = self._general_mode_draft(message)
                should_polish = True
                tool_log.append(
                    {
                        "tool": "general_mode",
                        "reason": "general_question",
                    }
                )
            elif self._is_candidate_search_request(lowered):
                answer, citations, branch_log = self._build_search_answer(message, job)
                should_polish = True
                tool_log.extend(branch_log)
            elif resume_explicitly_requested:
                answer, citations, branch_log = self._build_candidate_answer(job=job, resume=resume, message=message)
                should_polish = True
                tool_log.extend(branch_log)
            elif resume:
                answer, citations, branch_log = self._build_candidate_answer(job=job, resume=resume, message=message)
                should_polish = True
                tool_log.extend(branch_log)
            else:
                answer, citations, branch_log = self._build_search_answer(message, job)
                should_polish = True
                tool_log.extend(branch_log)

            for tool in tool_log:
                yield {"type": "tool_use", "tool": tool}

            answer_chunks = []
            if should_polish:
                polish_payload = {
                    "user_message": message,
                    "history": previous_turns,
                    "answer_mode": answer_mode,
                    "operating_mode": operating_mode,
                    "playbook_id": playbook_id,
                    "job_context": {
                        "job_id": job.id,
                        "title": job.title,
                        "required_skills": job.required_skills or [],
                        "preferred_skills": job.preferred_skills or [],
                    }
                    if job
                    else None,
                    "resume_context": {
                        "resume_id": resume.id,
                        "candidate_name": candidate_name_from_resume(resume),
                    }
                    if resume
                    else None,
                    "context_layers": context_layers,
                    "citations": citations[:12],
                    "tool_log": tool_log,
                    "response_style": response_style,
                    "draft_answer": answer,
                }
                
                # Consume synchronous stream in a background thread to not block FastAPI
                loop = asyncio.get_running_loop()
                queue = asyncio.Queue()
                
                def _consume_stream():
                    try:
                        for chunk in self.services.llm.generate_chat_answer_stream(polish_payload):
                            loop.call_soon_threadsafe(queue.put_nowait, chunk)
                    except Exception as e:
                        loop.call_soon_threadsafe(queue.put_nowait, e)
                    finally:
                        loop.call_soon_threadsafe(queue.put_nowait, None)

                import threading
                threading.Thread(target=_consume_stream, daemon=True).start()

                while True:
                    chunk = await queue.get()
                    if chunk is None:
                        break
                    if isinstance(chunk, Exception):
                        raise chunk
                    if chunk:
                        answer_chunks.append(chunk)
                        yield {"type": "text_delta", "text": chunk}
            else:
                for piece in _stream_answer_chunks(answer):
                    answer_chunks.append(piece)
                    yield {"type": "text_delta", "text": piece}

            final_answer = "".join(answer_chunks)

        except Exception as exc:
            tool_log.append({"tool": "copilot_error", "message": str(exc)})
            final_answer = (
                "I hit an internal error while preparing that recruiter answer. "
                "Please retry, or ask about the selected role, a candidate, comparison, or required skills."
            )
            yield {"type": "text_delta", "text": final_answer}

        self.db.add(
            ConversationTurn(
                conversation_id=conversation.id,
                role="user",
                content=message,
                answer_mode="recruiting",
                citations_json=[],
                tool_calls_log=[],
                metadata_json={
                    "job_id": job.id if job else None,
                    "resume_id": resume.id if resume else None,
                    "operating_mode": operating_mode,
                    "playbook_id": playbook_id,
                },
            )
        )
        self.db.add(
            ConversationTurn(
                conversation_id=conversation.id,
                role="assistant",
                content=final_answer,
                answer_mode=answer_mode,
                citations_json=citations[:12],
                tool_calls_log=tool_log,
                metadata_json={
                    "job_id": job.id if job else None,
                    "resume_id": resume.id if resume else None,
                    "operating_mode": operating_mode,
                    "playbook_id": playbook_id,
                    "context_layers": context_layers,
                },
            )
        )
        conversation.answer_mode = answer_mode
        conversation.last_message_preview = truncate(final_answer, limit=180)
        if conversation.title == "New conversation":
            conversation.title = self._conversation_title(job=job, resume=resume, message=message)
        self.db.commit()

        yield {
            "type": "done",
            "conversation_id": conversation.id,
            "session_id": conversation.id,
            "answer_mode": answer_mode,
            "operating_mode": operating_mode,
            "playbook_id": playbook_id,
        }
