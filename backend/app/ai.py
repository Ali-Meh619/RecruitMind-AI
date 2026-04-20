from __future__ import annotations

import json
import math
import re
import typing
from abc import ABC, abstractmethod
from typing import Any

from openai import OpenAI

from app.config import Settings
from app.pipeline import extract_structured_profile_heuristic, normalize_skill


def extract_json_object(text: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}


class EmbeddingProvider(ABC):
    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_text(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]


class HashEmbeddingProvider(EmbeddingProvider):
    def __init__(self, dimensions: int = 128) -> None:
        self.dimensions = dimensions

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            values = [0.0] * self.dimensions
            for token in re.findall(r"[a-z0-9+#.\-]+", text.lower()):
                index = abs(hash(token)) % self.dimensions
                values[index] += 1.0
            norm = math.sqrt(sum(value * value for value in values)) or 1.0
            vectors.append([value / norm for value in values])
        return vectors


class OpenAIEmbeddingProvider(EmbeddingProvider):
    def __init__(self, settings: Settings) -> None:
        self.client = OpenAI(api_key=settings.openai_api_key)
        self.model = settings.openai_embedding_model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        response = self.client.embeddings.create(model=self.model, input=texts)
        return [item.embedding for item in response.data]


class LLMProvider(ABC):
    @abstractmethod
    def extract_profile(self, raw_text: str, sections: dict[str, str]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def enhance_job(self, title: str, description_text: str, required_skills: list[str]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def generate_evaluation(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def generate_chat_answer(self, payload: dict[str, Any]) -> str:
        raise NotImplementedError

    @abstractmethod
    def generate_chat_answer_stream(self, payload: dict[str, Any]) -> Any:
        raise NotImplementedError

    @abstractmethod
    def parse_query_filters(self, query: str) -> dict[str, Any]:
        raise NotImplementedError


class MockLLMProvider(LLMProvider):
    def extract_profile(self, raw_text: str, sections: dict[str, str]) -> dict[str, Any]:
        return extract_structured_profile_heuristic(raw_text, sections)

    def enhance_job(self, title: str, description_text: str, required_skills: list[str]) -> dict[str, Any]:
        skills = sorted({normalize_skill(skill) for skill in required_skills if skill})
        suggested = [skill for skill in ["python", "aws", "docker", "communication", "leadership"] if skill not in skills]
        improved = description_text.strip()
        if "nice to have" not in improved.lower():
            improved += "\n\nNice to have:\n- Experience mentoring teammates\n- Strong written communication"
        return {
            "improved_description": improved,
            "suggested_required_skills": skills or suggested[:3],
            "suggested_preferred_skills": suggested[:3],
            "missing_requirements": ["Success metrics", "Team collaboration expectations"],
        }

    def generate_evaluation(self, payload: dict[str, Any]) -> dict[str, Any]:
        score = round(float(payload.get("skill_match", {}).get("score", 0)) * 100, 1)
        strengths = payload.get("strengths") or payload.get("matched_skills") or []
        gaps = payload.get("gaps") or payload.get("missing_skills") or []
        anomalies = payload.get("anomalies") or []
        dimension_scores = payload.get("dimension_scores") or {}
        claims = payload.get("claims") or []
        confidence = 0.88
        if anomalies:
            confidence -= min(0.18, len(anomalies) * 0.05)
        if not strengths:
            confidence -= 0.2

        recommendation = "strong_yes" if score >= 85 else "yes" if score >= 70 else "maybe" if score >= 55 else "no"
        summary = (
            f"{payload['candidate_name']} shows {', '.join(strengths[:3]) or 'partial'} alignment for "
            f"{payload['job_title']}. The profile indicates {payload.get('years_experience', 0)} years of experience"
            f" with notable evidence in the retrieved resume sections."
        )
        evidence = payload.get("evidence") or {}
        return {
            "match_score": score,
            "confidence": round(max(0.1, min(0.99, confidence)), 2),
            "recommendation": recommendation,
            "summary": summary,
            "strengths": strengths[:5],
            "gaps": gaps[:5],
            "anomalies": anomalies[:5],
            "evidence": evidence,
            "dimension_scores": dimension_scores,
            "claims": claims,
        }

    def generate_chat_answer(self, payload: dict[str, Any]) -> str:
        return payload.get("draft_answer") or ""

    def generate_chat_answer_stream(self, payload: dict[str, Any]) -> Any:
        # Mock streaming by yielding the draft answer in chunks
        draft = payload.get("draft_answer") or ""
        # Yield words to simulate streaming
        words = draft.split(" ")
        for i, word in enumerate(words):
            yield word + (" " if i < len(words) - 1 else "")

    def parse_query_filters(self, query: str) -> dict[str, Any]:
        filters: dict[str, Any] = {"skills": [], "min_years_experience": None, "min_score": None}
        year_match = re.search(r"(\d+)\+?\s*years", query, re.I)
        if year_match:
            filters["min_years_experience"] = int(year_match.group(1))
        score_match = re.search(r"above\s+(\d+)", query, re.I)
        if score_match:
            filters["min_score"] = int(score_match.group(1))
        skills = re.findall(r"\b(Python|AWS|React|FastAPI|Kubernetes|Docker|SQL|Machine Learning|LLM)\b", query, re.I)
        filters["skills"] = [normalize_skill(skill) for skill in skills]
        return filters


class OpenAILLMProvider(LLMProvider):
    def __init__(self, settings: Settings) -> None:
        self.client = OpenAI(api_key=settings.openai_api_key)
        self.model = settings.openai_model
        self.chat_model = settings.openai_chat_model

    def _completion(self, *, system: str, user: str, model: str | None = None) -> str:
        response = self.client.responses.create(
            model=model or self.model,
            instructions=system,
            input=user,
        )
        text = getattr(response, "output_text", None)
        if text:
            return text
        return str(response)

    def _stream_completion(self, *, system: str, user: str, model: str | None = None) -> typing.Iterator[str]:
        # Using chat completions for streaming support
        response = self.client.chat.completions.create(
            model=model or self.chat_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            stream=True,
        )
        for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def _json_completion(
        self,
        *,
        system: str,
        user: str,
        fallback: dict[str, Any] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        text = self._completion(system=system, user=user, model=model)
        parsed = extract_json_object(text)
        if parsed:
            return parsed
        return fallback or {}

    def extract_profile(self, raw_text: str, sections: dict[str, str]) -> dict[str, Any]:
        fallback = extract_structured_profile_heuristic(raw_text, sections)
        system = (
            "Extract a concise structured resume profile. Return JSON only with keys: "
            "name, email, phone, location, years_experience, summary, companies, education, skills, certifications, "
            "languages, work_history, projects, profile_highlights, domain_expertise. "
            "work_history should be a list of objects with employer, role_title, date_range, highlights. "
            "projects should be a list of objects with name and details."
        )
        user = f"Resume text:\n{raw_text[:12000]}"
        parsed = self._json_completion(system=system, user=user, fallback=fallback)
        parsed.setdefault("skills", fallback.get("skills", []))
        parsed.setdefault("work_history", fallback.get("work_history", []))
        parsed.setdefault("projects", fallback.get("projects", []))
        parsed.setdefault("profile_highlights", fallback.get("profile_highlights", []))
        parsed.setdefault("domain_expertise", fallback.get("domain_expertise", []))
        return parsed

    def enhance_job(self, title: str, description_text: str, required_skills: list[str]) -> dict[str, Any]:
        fallback = MockLLMProvider().enhance_job(title, description_text, required_skills)
        system = (
            "You improve job descriptions for a hiring dashboard. Return JSON only with keys: "
            "improved_description, suggested_required_skills, suggested_preferred_skills, missing_requirements."
        )
        user = json.dumps(
            {
                "title": title,
                "description_text": description_text,
                "required_skills": required_skills,
            },
            indent=2,
        )
        return self._json_completion(system=system, user=user, fallback=fallback)

    def generate_evaluation(self, payload: dict[str, Any]) -> dict[str, Any]:
        fallback = MockLLMProvider().generate_evaluation(payload)
        system = (
            "You are RecruitMind AI. Produce an evidence-grounded hiring evaluation. "
            "Return JSON only with keys: match_score, confidence, recommendation, summary, strengths, gaps, anomalies, "
            "evidence, dimension_scores, claims. Use a numeric match_score from 0 to 100 and a numeric confidence from 0.0 to 1.0. "
            "dimension_scores must stay aligned to the provided dimensions and claims must reference cited evidence where possible."
        )
        user = json.dumps(payload, indent=2)
        result = self._json_completion(system=system, user=user, fallback=fallback)
        result.setdefault("strengths", fallback["strengths"])
        result.setdefault("gaps", fallback["gaps"])
        result.setdefault("anomalies", fallback["anomalies"])
        result.setdefault("evidence", payload.get("evidence", {}))
        result.setdefault("dimension_scores", payload.get("dimension_scores", {}))
        result.setdefault("claims", payload.get("claims", []))
        return result

    def generate_chat_answer(self, payload: dict[str, Any]) -> str:
        answer_mode = payload.get("answer_mode", "recruiting")
        operating_mode = payload.get("operating_mode", "ask")
        response_style = payload.get("response_style", "grounded_answer")
        mode_instructions = {
            "ask": "Answer directly and concisely with the clearest evidence-backed conclusion first.",
            "plan": "Frame the response as a short plan with recommended next steps, decision points, and what evidence still matters.",
            "run": "Frame the response as an execution guide with the immediate action, dependencies, and any blocker or approval to watch for.",
            "monitor": "Frame the response around what to watch, what should trigger follow-up, and what the recruiter should review next.",
        }
        if answer_mode == "general":
            system = (
                "You are RecruitMind Copilot. The user asked a broader question outside the app's direct evidence base. "
                "Provide concise, professional general guidance, and avoid inventing any app-specific facts. "
                "If the app context is still relevant, mention it explicitly and distinguish general advice from grounded evidence. "
                "Never preface the answer with internal labels like 'general mode'."
            )
            system += (
                " Ignore plan/run/monitor workflow framing when the message is general knowledge or small-talk, "
                "even if the UI currently shows one of those modes."
            )
        else:
            system = (
                "You are RecruitMind Copilot. Answer only about uploaded resumes, job descriptions, evaluations, comparisons, "
                "reviews, and hiring workflow decisions unless the payload explicitly marks the answer as general mode. "
                "Use the provided draft_answer, citations, and tool context as the source of truth. "
                "Do not invent facts, and clearly say when the available evidence is insufficient. "
                "Be concise, factual, and grounded in the provided hiring context. "
                "Use markdown to format your response. Use **bold text** to highlight the most important facts, numbers, and conclusions. Use *italic text* to highlight risks or gaps. "
                "Use the layered context sections to stay oriented and never preface the answer with internal labels."
            )
            if response_style == "workflow_guidance":
                system += f" Current operating mode: {operating_mode}. {mode_instructions.get(operating_mode, mode_instructions['ask'])}"
            else:
                system += " Keep the answer direct and grounded. Do not reframe it as a plan, runbook, or monitor checklist unless the draft answer already requires that structure."
        if payload.get("playbook_id") and answer_mode != "general":
            system += " Follow the selected playbook when structuring the answer, but preserve the facts from the provided draft and citations."
        return self._completion(system=system, user=json.dumps(payload, indent=2), model=self.chat_model)

    def generate_chat_answer_stream(self, payload: dict[str, Any]) -> typing.Iterator[str]:
        answer_mode = payload.get("answer_mode", "recruiting")
        operating_mode = payload.get("operating_mode", "ask")
        response_style = payload.get("response_style", "grounded_answer")
        mode_instructions = {
            "ask": "Answer directly and concisely with the clearest evidence-backed conclusion first.",
            "plan": "Frame the response as a short plan with recommended next steps, decision points, and what evidence still matters.",
            "run": "Frame the response as an execution guide with the immediate action, dependencies, and any blocker or approval to watch for.",
            "monitor": "Frame the response around what to watch, what should trigger follow-up, and what the recruiter should review next.",
        }
        if answer_mode == "general":
            system = (
                "You are RecruitMind Copilot. The user asked a broader question outside the app's direct evidence base. "
                "Provide concise, professional general guidance, and avoid inventing any app-specific facts. "
                "If the app context is still relevant, mention it explicitly and distinguish general advice from grounded evidence. "
                "Never preface the answer with internal labels like 'general mode'."
            )
            system += (
                " Ignore plan/run/monitor workflow framing when the message is general knowledge or small-talk, "
                "even if the UI currently shows one of those modes."
            )
        else:
            system = (
                "You are RecruitMind Copilot. Answer only about uploaded resumes, job descriptions, evaluations, comparisons, "
                "reviews, and hiring workflow decisions unless the payload explicitly marks the answer as general mode. "
                "Use the provided draft_answer, citations, and tool context as the source of truth. "
                "Do not invent facts, and clearly say when the available evidence is insufficient. "
                "Be concise, factual, and grounded in the provided hiring context. "
                "Use markdown to format your response. Use **bold text** to highlight the most important facts, numbers, and conclusions. Use *italic text* to highlight risks or gaps. "
                "Use the layered context sections to stay oriented and never preface the answer with internal labels."
            )
            if response_style == "workflow_guidance":
                system += f" Current operating mode: {operating_mode}. {mode_instructions.get(operating_mode, mode_instructions['ask'])}"
            else:
                system += " Keep the answer direct and grounded. Do not reframe it as a plan, runbook, or monitor checklist unless the draft answer already requires that structure."
        if payload.get("playbook_id") and answer_mode != "general":
            system += " Follow the selected playbook when structuring the answer, but preserve the facts from the provided draft and citations."
        
        yield from self._stream_completion(system=system, user=json.dumps(payload, indent=2), model=self.chat_model)

    def parse_query_filters(self, query: str) -> dict[str, Any]:
        fallback = MockLLMProvider().parse_query_filters(query)
        system = (
            "Convert a hiring search query into JSON only with keys: "
            "skills, min_years_experience, min_score, names, intent."
        )
        parsed = self._json_completion(system=system, user=query, fallback=fallback, model=self.chat_model)
        parsed["skills"] = [normalize_skill(skill) for skill in parsed.get("skills", fallback.get("skills", [])) if skill]
        return parsed


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.openai_embeddings_enabled:
        try:
            return OpenAIEmbeddingProvider(settings)
        except Exception:
            pass
    return HashEmbeddingProvider()


def build_llm_provider(settings: Settings) -> LLMProvider:
    if settings.openai_enabled:
        try:
            return OpenAILLMProvider(settings)
        except Exception:
            pass
    return MockLLMProvider()
