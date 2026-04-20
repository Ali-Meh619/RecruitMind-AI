from __future__ import annotations

from datetime import timedelta

from conftest import build_pdf_bytes, wait_for
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Evaluation, JobCandidate, utc_now


def upload_resume(client, filename: str, lines: list[str]) -> str:
    response = client.post("/api/resumes/upload", files={"files": (filename, build_pdf_bytes(lines), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


def test_job_monitors_and_outreach_draft_cover_role_follow_ups(client):
    strong_resume_id = upload_resume(
        client,
        "strong_monitor.pdf",
        [
            "Tessa Holt",
            "tessa@example.com | +1 555 600 1000 | Remote",
            "Summary",
            "Platform engineer with Python, FastAPI, AWS, Docker, and mentoring experience.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Leadership",
        ],
    )
    stalled_resume_id = upload_resume(
        client,
        "stalled_monitor.pdf",
        [
            "Jordan Lane",
            "jordan@example.com | +1 555 600 2000 | Austin, TX",
            "Summary",
            "Backend engineer with Python, AWS, and support for distributed services.",
            "Skills",
            "Python, AWS, SQL",
        ],
    )
    wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(client.get("/api/resumes/").json()) == 2
        and all(item["parse_status"] == "done" for item in client.get("/api/resumes/").json())
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Monitor Validation Role",
            "description_text": "Need Python, FastAPI, AWS, and delivery ownership.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": ["Leadership"],
            "is_active": True,
        },
    ).json()

    added = client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [strong_resume_id, stalled_resume_id], "source": "library"},
    )
    assert added.status_code == 200, added.text
    candidates = added.json()
    run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={}).json()
    wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        else None,
        attempts=80,
    )

    strong_monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "strong_new_applicants", "frequency": "manual", "config_json": {"min_score": 0}},
    )
    assert strong_monitor.status_code == 200, strong_monitor.text
    strong_payload = strong_monitor.json()
    assert "ready for attention" in strong_payload["latest_summary"]
    assert strong_payload["recommended_actions_json"][0]["route"] == "/review"

    db = SessionLocal()
    try:
        stalled_candidate = db.get(JobCandidate, next(candidate["id"] for candidate in candidates if candidate["resume_id"] == stalled_resume_id))
        assert stalled_candidate is not None
        stalled_candidate.updated_at = utc_now() - timedelta(days=2)
        db.commit()
    finally:
        db.close()

    stalled_monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "stalled_candidates", "frequency": "manual", "config_json": {"stale_after_hours": 1}},
    )
    assert stalled_monitor.status_code == 200, stalled_monitor.text
    stalled_payload = stalled_monitor.json()
    assert "stalled" in stalled_payload["latest_summary"]
    assert stalled_payload["latest_snapshot_json"]["candidates"]

    digest_monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "daily_digest", "frequency": "daily", "config_json": {}},
    )
    assert digest_monitor.status_code == 200, digest_monitor.text
    digest_payload = digest_monitor.json()
    assert "Daily digest for Monitor Validation Role" in digest_payload["latest_summary"]
    assert "required_skill_gaps" in digest_payload["latest_snapshot_json"]

    listed = client.get(f"/api/jobs/{job['id']}/monitors/").json()
    assert len(listed) == 3

    outreach = client.post(
        f"/api/jobs/{job['id']}/candidates/{candidates[0]['id']}/outreach-draft"
    )
    assert outreach.status_code == 200, outreach.text
    outreach_payload = outreach.json()
    assert outreach_payload["candidate_name"]
    assert outreach_payload["subject"].startswith("Monitor Validation Role opportunity")
    assert "I’m reaching out" in outreach_payload["body"] or "I'm reaching out" in outreach_payload["body"]


def test_monitor_validation_and_disabled_status_are_enforced(client):
    resume_id = upload_resume(
        client,
        "monitor_validation_resume.pdf",
        [
            "Morgan Lee",
            "morgan@example.com | +1 555 700 1000 | Remote",
            "Summary",
            "Backend engineer with Python and AWS experience.",
            "Skills",
            "Python, AWS",
        ],
    )
    wait_for(
        client,
        lambda: client.get(f"/api/resumes/{resume_id}").json()
        if client.get(f"/api/resumes/{resume_id}").json()["parse_status"] == "done"
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Monitor Guardrails Role",
            "description_text": "Need Python and AWS depth.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": [],
            "is_active": True,
        },
    ).json()
    client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [resume_id], "source": "library"},
    ).raise_for_status()

    invalid = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "stalled_candidates", "config_json": {"stale_after_hours": "soon"}},
    )
    assert invalid.status_code == 422

    disabled = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "daily_digest", "status": "disabled", "frequency": "daily", "config_json": {}},
    )
    assert disabled.status_code == 200, disabled.text
    disabled_payload = disabled.json()
    assert disabled_payload["status"] == "disabled"

    evaluate_disabled = client.post(f"/api/jobs/{job['id']}/monitors/{disabled_payload['id']}/evaluate")
    assert evaluate_disabled.status_code == 409


def test_outreach_draft_falls_back_to_template_when_llm_fails(client, monkeypatch):
    resume_id = upload_resume(
        client,
        "fallback_outreach.pdf",
        [
            "Robin Diaz",
            "robin@example.com | +1 555 710 1000 | Remote",
            "Summary",
            "Recruiting pipeline candidate with Python and FastAPI depth.",
            "Skills",
            "Python, FastAPI, AWS",
        ],
    )
    wait_for(
        client,
        lambda: client.get(f"/api/resumes/{resume_id}").json()
        if client.get(f"/api/resumes/{resume_id}").json()["parse_status"] == "done"
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Fallback Outreach Role",
            "description_text": "Need Python, FastAPI, and AWS.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": [],
            "is_active": True,
        },
    ).json()
    candidates = client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [resume_id], "source": "library"},
    ).json()

    services = client.app.state.services

    def broken_generate_chat_answer(_payload):
        raise RuntimeError("LLM unavailable")

    monkeypatch.setattr(services.llm, "generate_chat_answer", broken_generate_chat_answer)

    response = client.post(f"/api/jobs/{job['id']}/candidates/{candidates[0]['id']}/outreach-draft")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["subject"].startswith("Fallback Outreach Role opportunity")
    assert "I’m reaching out" in payload["body"] or "I'm reaching out" in payload["body"]


def test_stalled_monitor_snapshot_ignores_in_progress_evaluations(client):
    resume_id = upload_resume(
        client,
        "stalled_snapshot.pdf",
        [
            "Skyler Moss",
            "skyler@example.com | +1 555 720 1000 | Remote",
            "Summary",
            "Backend engineer with Python, FastAPI, and AWS experience.",
            "Skills",
            "Python, FastAPI, AWS",
        ],
    )
    wait_for(
        client,
        lambda: client.get(f"/api/resumes/{resume_id}").json()
        if client.get(f"/api/resumes/{resume_id}").json()["parse_status"] == "done"
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Stalled Snapshot Role",
            "description_text": "Need Python, FastAPI, and AWS.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": [],
            "is_active": True,
        },
    ).json()
    candidate = client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [resume_id], "source": "library"},
    ).json()[0]
    run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={}).json()
    wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        else None,
        attempts=80,
    )

    db = SessionLocal()
    try:
        stalled_candidate = db.get(JobCandidate, candidate["id"])
        evaluation = db.scalars(
            select(Evaluation).where(Evaluation.job_id == job["id"], Evaluation.resume_id == resume_id)
        ).first()
        assert stalled_candidate is not None
        assert evaluation is not None
        stalled_candidate.updated_at = utc_now() - timedelta(days=2)
        evaluation.status = "processing"
        db.commit()
    finally:
        db.close()

    stalled_monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "stalled_candidates", "frequency": "manual", "config_json": {"stale_after_hours": 1}},
    )
    assert stalled_monitor.status_code == 200, stalled_monitor.text
    snapshot_candidate = stalled_monitor.json()["latest_snapshot_json"]["candidates"][0]
    assert snapshot_candidate["match_score"] is None
    assert snapshot_candidate["reviewer_status"] is None
