from __future__ import annotations

import json
import os
import shutil
import sys
from io import BytesIO
from pathlib import Path


RUNTIME = Path(__file__).resolve().parent / "_eval_runtime"
BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
if BACKEND_ROOT.as_posix() not in sys.path:
    sys.path.insert(0, BACKEND_ROOT.as_posix())

os.environ["LLM_MODE"] = "mock"
os.environ["EMBEDDING_MODE"] = "mock"
os.environ["VECTOR_STORE"] = "memory"
os.environ["DATABASE_URL"] = f"sqlite:///{(RUNTIME / 'eval.db').as_posix()}"
os.environ["UPLOAD_DIR"] = (RUNTIME / "uploads").as_posix()
os.environ["THUMBNAIL_DIR"] = (RUNTIME / "thumbnails").as_posix()
os.environ["VECTOR_DATA_DIR"] = (RUNTIME / "vector").as_posix()
os.environ["OPENAI_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from main import app  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.services import build_services  # noqa: E402


RESUMES = [
    (
        "sarah_chen.pdf",
        [
            "Sarah Chen",
            "sarah@example.com | +1 555 200 1000 | Vancouver, BC",
            "Summary",
            "Senior platform engineer with 8 years shipping Python, FastAPI, AWS, Docker, Kubernetes, and team mentorship.",
            "Experience",
            "Nimbus Labs 2021-2025 Senior Platform Engineer led API modernization and mentored 4 engineers.",
            "Northstar Cloud 2017-2021 Software Engineer built Python services and AWS infrastructure.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Kubernetes, SQL, Leadership, Mentoring",
        ],
    ),
    (
        "dana_sosa.pdf",
        [
            "Dana Sosa",
            "dana@example.com | +1 555 123 3333 | Austin, TX",
            "Summary",
            "Cloud platform engineer with 7 years building K8s clusters and Amazon Web Services automation.",
            "Experience",
            "Atlas Systems 2019-2025 Platform Engineer deployed Docker services and Kubernetes tooling.",
            "North Grid 2016-2019 DevOps Engineer automated AWS infrastructure and incident response.",
            "Skills",
            "K8s, Amazon Web Services, Docker, Terraform, Linux, Python",
        ],
    ),
    (
        "isaac_morgan.pdf",
        [
            "Isaac Morgan",
            "isaac@example.com | +1 555 882 0088 | New York, NY",
            "Summary",
            "Machine learning engineer with 7 years in Python, AWS, data pipelines, LLM evaluation, and retrieval systems.",
            "Experience",
            "Axiom AI 2021-2025 Staff ML Engineer built RAG systems, model evaluation harnesses, and production scoring tools.",
            "Helios Data 2018-2021 ML Engineer created Python pipelines and AWS batch inference jobs.",
            "Skills",
            "Python, AWS, ML, LLM, Docker, Airflow, Data Analysis, RAG",
        ],
    ),
    (
        "bob_stone.pdf",
        [
            "Bob Stone",
            "bob@example.com | Toronto, ON",
            "Summary",
            "Python Python Python AWS AWS AWS platform engineer and consultant.",
            "Experience",
            "Legacy Corp 2013-2014 Support Engineer maintained tools.",
            "Independent 2018-2020 Contractor worked on Python automation and AWS migration.",
            "Skills",
            "Python, AWS, Docker, Python, Python, Python, Python, Python, Python",
        ],
    ),
    (
        "maya_patel.pdf",
        [
            "Maya Patel",
            "maya@example.com | +1 555 900 1111 | Seattle, WA",
            "Summary",
            "Frontend engineer with 6 years in React, TypeScript, design systems, and analytics dashboards.",
            "Experience",
            "Orbit UI 2020-2025 Senior Frontend Engineer led analytics UX and design systems.",
            "Skills",
            "React, TypeScript, JavaScript, Accessibility, Design Systems",
        ],
    ),
]

JOBS = [
    {
        "key": "platform",
        "expected_top": "Sarah Chen",
        "expected_flagged": "Bob Stone",
        "payload": {
            "title": "Senior Python Platform Engineer",
            "department": "Platform",
            "seniority_level": "Senior",
            "description_text": "Own Python and FastAPI backend services, AWS infrastructure, Docker delivery, Kubernetes operations, and team mentorship.",
            "required_skills": ["Python", "FastAPI", "AWS", "Docker"],
            "preferred_skills": ["Kubernetes", "Leadership"],
            "is_active": True,
        },
    },
    {
        "key": "cloud",
        "expected_top": "Dana Sosa",
        "expected_flagged": "Bob Stone",
        "payload": {
            "title": "Cloud Platform Engineer",
            "department": "Infrastructure",
            "seniority_level": "Senior",
            "description_text": "Operate Kubernetes clusters, AWS infrastructure, Docker deployments, Terraform automation, and Python tooling.",
            "required_skills": ["Kubernetes", "AWS", "Docker"],
            "preferred_skills": ["Python", "Terraform"],
            "is_active": True,
        },
    },
    {
        "key": "llm",
        "expected_top": "Isaac Morgan",
        "expected_flagged": "Bob Stone",
        "payload": {
            "title": "LLM Evaluation Engineer",
            "department": "AI",
            "seniority_level": "Senior",
            "description_text": "Build evaluation systems for LLM and RAG applications using Python, AWS, data pipelines, and evidence-grounded scoring.",
            "required_skills": ["Python", "LLM", "AWS"],
            "preferred_skills": ["RAG", "ML", "Airflow"],
            "is_active": True,
        },
    },
]


def build_pdf(lines: list[str]) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    _, height = letter
    y = height - 60
    for line in lines:
        pdf.drawString(54, y, line)
        y -= 18
        if y < 72:
            pdf.showPage()
            y = height - 60
    pdf.save()
    return buffer.getvalue()


def wait_until(predicate, *, attempts: int = 120):
    import time

    for _ in range(attempts):
        result = predicate()
        if result:
            return result
        time.sleep(0.15)
    raise RuntimeError("Condition was not met in time")


def reset_runtime() -> None:
    engine.dispose()
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    (RUNTIME / "uploads").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "thumbnails").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "vector").mkdir(parents=True, exist_ok=True)
    app.state.services = build_services(get_settings())
    Base.metadata.create_all(bind=engine)


def upload(client: TestClient, filename: str, lines: list[str]) -> str:
    response = client.post("/api/resumes/upload", files={"files": (filename, build_pdf(lines), "application/pdf")})
    response.raise_for_status()
    return response.json()[0]["id"]


def flatten_evaluations(resumes: list[dict], job_id: str) -> list[dict]:
    rows = []
    for resume in resumes:
        for evaluation in resume.get("evaluations", []):
            if evaluation["job_id"] == job_id:
                rows.append(
                    {
                        **evaluation,
                        "candidate_name": (resume.get("parsed_data") or {}).get("name") or resume["filename"],
                    }
                )
    rows.sort(key=lambda item: item["match_score"] or 0, reverse=True)
    return rows


def stream_chat(client: TestClient, message: str, **extra_payload) -> str:
    chunks: list[str] = []
    with client.stream("POST", "/api/chat/", json={"message": message, "history": [], **extra_payload}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line or not line.startswith("data: "):
                continue
            payload = json.loads(line.replace("data: ", "", 1))
            if payload["type"] == "text_delta":
                chunks.append(payload["text"])
    return "".join(chunks)


def main() -> None:
    reset_runtime()
    results = []

    with TestClient(app) as client:
        prepared_resumes = [(filename, build_pdf(lines)) for filename, lines in RESUMES]
        uploaded_ids = []
        for filename, pdf_bytes in prepared_resumes:
            response = client.post("/api/resumes/upload", files={"files": (filename, pdf_bytes, "application/pdf")})
            response.raise_for_status()
            uploaded_ids.append(response.json()[0]["id"])

        duplicate = client.post(
            "/api/resumes/upload",
            files={"files": (prepared_resumes[0][0], prepared_resumes[0][1], "application/pdf")},
        )
        duplicate.raise_for_status()

        parsed = wait_until(
            lambda: client.get("/api/resumes/").json()
            if len(client.get("/api/resumes/").json()) == len(RESUMES)
            and all(item["parse_status"] == "done" for item in client.get("/api/resumes/").json())
            else None
        )

        if len(parsed) != len(RESUMES):
            raise RuntimeError("Duplicate upload produced extra resume rows")

        for job_spec in JOBS:
            job = client.post("/api/jobs/", json=job_spec["payload"]).json()
            enhance = client.post(f"/api/jobs/{job['id']}/enhance").json()
            if not enhance["improved_description"] or not enhance["missing_requirements"]:
                raise RuntimeError(f"Enhancement response incomplete for {job['title']}")

            client.post(f"/api/analyze/job/{job['id']}", json={"resume_ids": uploaded_ids})
            evaluated = wait_until(
                lambda: client.get("/api/resumes/").json()
                if len(flatten_evaluations(client.get("/api/resumes/").json(), job["id"])) == len(uploaded_ids)
                and all(
                    evaluation["status"] == "complete"
                    for evaluation in flatten_evaluations(client.get("/api/resumes/").json(), job["id"])
                )
                else None
            )

            evaluations = flatten_evaluations(evaluated, job["id"])
            top_candidate = evaluations[0]["candidate_name"]
            flagged = next(row for row in evaluations if row["candidate_name"] == job_spec["expected_flagged"])
            compare = client.post(
                "/api/analyze/compare",
                json={"job_id": job["id"], "resume_ids": uploaded_ids},
            ).json()

            ranking_ok = top_candidate == job_spec["expected_top"]
            flagged_ok = flagged["reviewer_status"] == "flagged"
            compare_ok = compare["candidates"][0]["candidate_name"] == job_spec["expected_top"]
            if not (ranking_ok and flagged_ok and compare_ok):
                raise RuntimeError(
                    f"Scenario failed for {job['title']}: ranking_ok={ranking_ok}, flagged_ok={flagged_ok}, compare_ok={compare_ok}"
                )

            results.append(
                {
                    "title": job["title"],
                    "expected_top": job_spec["expected_top"],
                    "actual_top": top_candidate,
                    "top_score": evaluations[0]["match_score"],
                    "flagged_candidate": flagged["candidate_name"],
                    "flagged_anomalies": flagged["anomalies"],
                    "compare_top": compare["candidates"][0]["candidate_name"],
                    "enhancement_missing_requirements": enhance["missing_requirements"],
                    "ranking_ok": ranking_ok,
                    "flagged_ok": flagged_ok,
                    "compare_ok": compare_ok,
                }
            )

        latest_resumes = client.get("/api/resumes/").json()
        llm_job = next(item for item in results if item["title"] == "LLM Evaluation Engineer")
        llm_job_id = next(job for job in client.get("/api/jobs/").json() if job["title"] == "LLM Evaluation Engineer")["id"]
        llm_evaluations = flatten_evaluations(latest_resumes, llm_job_id)
        top_eval = llm_evaluations[0]

        review = client.post(
            "/api/reviews/",
            json={
                "evaluation_id": top_eval["id"],
                "decision": "approved",
                "reviewer_note": "Approved during mock evaluation harness.",
                "reviewer_id": "eval_runner",
            },
        )
        review.raise_for_status()

        search_answer = stream_chat(client, "Show me candidates with Python and 5+ years experience", selected_job_id=llm_job_id)
        if not any(name in search_answer for name in ["Sarah", "Dana", "Isaac"]):
            raise RuntimeError("Chat search failed to mention expected candidates")
        requirements_answer = stream_chat(client, "What are the required skills for the current role?", selected_job_id=llm_job_id)
        if not all(skill in requirements_answer for skill in ["Python", "LLM", "AWS"]):
            raise RuntimeError("Job-scoped chat requirements answer missed expected skills")
        weakness_answer = stream_chat(
            client,
            "Summarize the weaknesses of the current top-ranked candidate",
            selected_job_id=llm_job_id,
        )
        if "Weakness summary" not in weakness_answer:
            raise RuntimeError("Weakness summary chat answer did not return the specialized response")

        approvals_before = len([item for item in client.get("/api/reviews/").json() if item["decision"] == "approved"])
        bulk_preview_answer = stream_chat(client, "Approve all candidates above 90%", selected_job_id=llm_job_id)
        if "confirm approve above 90" not in bulk_preview_answer:
            raise RuntimeError("Bulk approval preview did not ask for explicit confirmation")
        bulk_answer = stream_chat(client, "confirm approve above 90", selected_job_id=llm_job_id)
        approvals_after = len([item for item in client.get("/api/reviews/").json() if item["decision"] == "approved"])
        repeat_bulk_preview_answer = stream_chat(client, "Approve all candidates above 90%", selected_job_id=llm_job_id)
        if "confirm approve above 90" not in repeat_bulk_preview_answer:
            raise RuntimeError("Repeat bulk approval preview did not ask for explicit confirmation")
        repeat_bulk_answer = stream_chat(client, "confirm approve above 90", selected_job_id=llm_job_id)
        approvals_after_repeat = len([item for item in client.get("/api/reviews/").json() if item["decision"] == "approved"])

        if approvals_after < approvals_before or approvals_after_repeat != approvals_after:
            raise RuntimeError("Bulk approval idempotency check failed")

        overview = client.get("/api/analytics/overview").json()
        if overview["total_resumes"] != len(RESUMES) or overview["total_jobs"] != len(JOBS):
            raise RuntimeError("Analytics overview counts are incorrect")

        report = {
            "scenario_count": len(results),
            "pass_rate": sum(1 for result in results if result["ranking_ok"] and result["flagged_ok"] and result["compare_ok"]) / max(1, len(results)),
            "results": results,
            "chat_checks": {
                "search_answer_excerpt": search_answer[:240],
                "requirements_answer_excerpt": requirements_answer[:200],
                "weakness_answer_excerpt": weakness_answer[:200],
                "bulk_approval_preview": bulk_preview_answer,
                "bulk_approval_answer": bulk_answer,
                "repeat_bulk_approval_preview": repeat_bulk_preview_answer,
                "repeat_bulk_approval_answer": repeat_bulk_answer,
                "approved_reviews_before": approvals_before,
                "approved_reviews_after": approvals_after,
                "approved_reviews_after_repeat": approvals_after_repeat,
            },
            "analytics": overview,
        }

    print(json.dumps(report, indent=2))
    if report["pass_rate"] < 1.0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
