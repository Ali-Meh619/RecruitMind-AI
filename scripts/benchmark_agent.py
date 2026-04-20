from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


RUNTIME = Path(__file__).resolve().parent / "_benchmark_runtime"
BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
if BACKEND_ROOT.as_posix() not in sys.path:
    sys.path.insert(0, BACKEND_ROOT.as_posix())
os.environ["LLM_MODE"] = "mock"
os.environ["EMBEDDING_MODE"] = "mock"
os.environ["VECTOR_STORE"] = "memory"
os.environ["DATABASE_URL"] = f"sqlite:///{(RUNTIME / 'benchmark.db').as_posix()}"
os.environ["UPLOAD_DIR"] = (RUNTIME / "uploads").as_posix()
os.environ["THUMBNAIL_DIR"] = (RUNTIME / "thumbnails").as_posix()
os.environ["VECTOR_DATA_DIR"] = (RUNTIME / "vector").as_posix()
os.environ["OPENAI_API_KEY"] = ""

from main import app  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.services import build_services  # noqa: E402


def pdf_bytes(lines: list[str]) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    _, height = letter
    y = height - 60
    for line in lines:
        pdf.drawString(54, y, line)
        y -= 18
    pdf.save()
    return buffer.getvalue()


def wait_until(predicate, *, attempts: int = 120):
    for _ in range(attempts):
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for benchmark condition")


def synthetic_resume(index: int) -> tuple[str, list[str]]:
    seniority = 5 + (index % 6)
    return (
        f"candidate_{index}.pdf",
        [
            f"Candidate {index}",
            f"candidate{index}@example.com | +1 555 100 {index:04d} | Remote",
            "Summary",
            f"Backend engineer with {seniority} years in Python, AWS, Docker, FastAPI, and platform tooling.",
            "Experience",
            f"Cloud Systems 2021-2025 Senior Engineer led Python APIs and Docker delivery for workload {index}.",
            f"North Grid 2017-2021 Engineer automated AWS workflows and incident response for workload {index}.",
            "Skills",
            "Python, AWS, Docker, FastAPI, SQL, Leadership",
        ],
    )


def reset_runtime() -> None:
    engine.dispose()
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    (RUNTIME / "uploads").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "thumbnails").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "vector").mkdir(parents=True, exist_ok=True)
    app.state.services = build_services(get_settings())
    Base.metadata.create_all(bind=engine)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark RecruitMind batch analysis throughput.")
    parser.add_argument("--count", type=int, default=20, help="Number of synthetic resumes to generate")
    args = parser.parse_args()

    reset_runtime()

    with TestClient(app) as client:
        upload_start = time.perf_counter()
        resume_ids = []
        for index in range(args.count):
            filename, lines = synthetic_resume(index)
            response = client.post("/api/resumes/upload", files={"files": (filename, pdf_bytes(lines), "application/pdf")})
            response.raise_for_status()
            resume_ids.append(response.json()[0]["id"])
        upload_seconds = time.perf_counter() - upload_start

        wait_until(
            lambda: client.get("/api/resumes/").json()
            if len(client.get("/api/resumes/").json()) == args.count
            and all(item["parse_status"] == "done" for item in client.get("/api/resumes/").json())
            else None
        )

        job = client.post(
            "/api/jobs/",
            json={
                "title": "Benchmark Platform Engineer",
                "department": "Platform",
                "seniority_level": "Senior",
                "description_text": "Evaluate Python, FastAPI, AWS, Docker, and leadership capabilities.",
                "required_skills": ["Python", "FastAPI", "AWS", "Docker"],
                "preferred_skills": ["Leadership"],
                "is_active": True,
            },
        ).json()

        analysis_start = time.perf_counter()
        client.post(f"/api/analyze/job/{job['id']}", json={"resume_ids": resume_ids})
        wait_until(
            lambda: client.get("/api/resumes/").json()
            if sum(
                1
                for resume in client.get("/api/resumes/").json()
                for evaluation in resume.get("evaluations", [])
                if evaluation["job_id"] == job["id"] and evaluation["status"] == "complete"
            )
            == args.count
            else None
        )
        analysis_seconds = time.perf_counter() - analysis_start

        report = {
            "resume_count": args.count,
            "upload_seconds": round(upload_seconds, 3),
            "analysis_seconds": round(analysis_seconds, 3),
            "seconds_per_resume": round(analysis_seconds / max(1, args.count), 3),
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
