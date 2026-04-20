"""Difficult integration scenarios: workflow semantics, upload edge cases, and analytics invariants."""

from __future__ import annotations

from conftest import build_pdf_bytes, wait_for


def _upload(client, name: str, lines: list[str]) -> str:
    response = client.post(
        "/api/resumes/upload",
        files={"files": (name, build_pdf_bytes(lines), "application/pdf")},
    )
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


def test_strong_applicant_monitor_excludes_rejected_candidates(client):
    """Rejected high scorers must not appear as 'needs attention' in the strong-new-applicants digest."""
    rid_a = _upload(
        client,
        "alpha_strong.pdf",
        [
            "Alex Strong",
            "alex@example.com | +1 555 100 0001 | Remote",
            "Summary",
            "Staff engineer with Python, FastAPI, AWS, Kubernetes, and platform ownership.",
            "Skills",
            "Python, FastAPI, AWS, Kubernetes, Docker, SQL",
        ],
    )
    rid_b = _upload(
        client,
        "beta_strong.pdf",
        [
            "Blair Strong",
            "blair@example.com | +1 555 100 0002 | Remote",
            "Summary",
            "Senior backend engineer with Python, FastAPI, AWS, and distributed systems.",
            "Skills",
            "Python, FastAPI, AWS, Docker, PostgreSQL",
        ],
    )
    wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(client.get("/api/resumes/").json()) == 2
        and all(r["parse_status"] == "done" for r in client.get("/api/resumes/").json())
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Adversarial Monitor Role",
            "description_text": "Python, FastAPI, AWS platform ownership.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": ["Kubernetes"],
            "is_active": True,
        },
    ).json()

    client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [rid_a, rid_b], "source": "library"},
    ).raise_for_status()
    run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={}).json()
    wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        else None,
        attempts=80,
    )

    candidates = client.get(f"/api/jobs/{job['id']}/candidates/").json()
    by_resume = {c["resume_id"]: c for c in candidates}
    eval_a = by_resume[rid_a]["latest_evaluation"]
    eval_b = by_resume[rid_b]["latest_evaluation"]
    assert eval_a and eval_b
    assert eval_a["status"] == "complete" and eval_b["status"] == "complete"

    # Reject the higher-scoring candidate so the monitor must not surface them.
    top_eval, other_eval = (
        (eval_a, eval_b) if (eval_a["match_score"] or 0) >= (eval_b["match_score"] or 0) else (eval_b, eval_a)
    )
    client.post(
        "/api/reviews/",
        json={
            "evaluation_id": top_eval["id"],
            "decision": "rejected",
            "reviewer_note": "Adversarial test rejection",
            "reviewer_id": "ignored_by_server",
        },
    ).raise_for_status()

    monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "strong_new_applicants", "frequency": "manual", "config_json": {"min_score": 0}},
    )
    assert monitor.status_code == 200, monitor.text
    payload = monitor.json()
    rejected_resume = rid_a if top_eval["id"] == eval_a["id"] else rid_b
    snap_ids = {c["resume_id"] for c in payload["latest_snapshot_json"]["candidates"]}
    assert rejected_resume not in snap_ids
    # The non-rejected candidate should still be eligible when above threshold.
    other_resume = rid_b if rejected_resume == rid_a else rid_a
    assert other_resume in snap_ids


def test_pdf_upload_accepts_utf8_bom_before_magic_bytes(client):
    """Some tools prepend a UTF-8 BOM; uploads should still validate as PDF."""
    pdf = build_pdf_bytes(
        [
            "Casey ByteOrder",
            "casey@example.com | +1 555 900 9000 | Remote",
            "Summary",
            "Senior platform engineer with Python, FastAPI, AWS, Docker, Kubernetes, and platform ownership for BOM upload regression.",
            "Experience",
            "Nimbus Labs 2021-2025 Senior Engineer led API modernization, on-call rotation, and mentoring across four engineers.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Kubernetes, SQL, Leadership",
        ]
    )
    body = b"\xef\xbb\xbf" + pdf
    response = client.post(
        "/api/resumes/upload",
        files={"files": ("bom_resume.pdf", body, "application/pdf")},
    )
    assert response.status_code == 200, response.text
    resume_id = response.json()[0]["id"]

    def done():
        payload = client.get(f"/api/resumes/{resume_id}").json()
        return payload if payload["parse_status"] == "done" else None

    wait_for(client, done, attempts=80)


def test_upload_rejects_completely_empty_pdf_file(client):
    response = client.post(
        "/api/resumes/upload",
        files={"files": ("empty.pdf", b"", "application/pdf")},
    )
    assert response.status_code == 400
    assert "not a valid PDF" in response.json()["detail"]


def test_strong_applicant_threshold_is_inclusive_on_min_score(client):
    """Candidates with match_score == min_score must be included (boundary contract)."""
    rid = _upload(
        client,
        "edge_threshold.pdf",
        [
            "Dana Edge",
            "dana@example.com | +1 555 200 2002 | Remote",
            "Summary",
            "Senior backend engineer with Python, FastAPI, AWS, Docker, PostgreSQL, and ownership of production services.",
            "Experience",
            "Atlas Systems 2019-2025 Platform Engineer deployed Docker services, AWS infrastructure, and incident response.",
            "Skills",
            "Python, FastAPI, AWS, Docker, PostgreSQL, Terraform",
        ],
    )
    wait_for(
        client,
        lambda: client.get(f"/api/resumes/{rid}").json()
        if client.get(f"/api/resumes/{rid}").json()["parse_status"] == "done"
        else None,
        attempts=80,
    )
    job = client.post(
        "/api/jobs/",
        json={
            "title": "Threshold Edge Role",
            "description_text": "Python and AWS.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": [],
            "is_active": True,
        },
    ).json()
    client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [rid], "source": "library"},
    ).raise_for_status()
    run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={}).json()
    wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        else None,
        attempts=80,
    )
    score = client.get(f"/api/jobs/{job['id']}/candidates/").json()[0]["latest_evaluation"]["match_score"]
    assert score is not None
    floor = int(score)

    monitor = client.post(
        f"/api/jobs/{job['id']}/monitors/",
        json={"kind": "strong_new_applicants", "frequency": "manual", "config_json": {"min_score": floor}},
    )
    assert monitor.status_code == 200, monitor.text
    snap = monitor.json()["latest_snapshot_json"]
    assert any(c["resume_id"] == rid for c in snap["candidates"])

    if floor < 100:
        monitor_high = client.post(
            f"/api/jobs/{job['id']}/monitors/",
            json={"kind": "strong_new_applicants", "frequency": "manual", "config_json": {"min_score": floor + 1}},
        )
        assert monitor_high.status_code == 200, monitor_high.text
        snap_high = monitor_high.json()["latest_snapshot_json"]
        assert not snap_high["candidates"]
