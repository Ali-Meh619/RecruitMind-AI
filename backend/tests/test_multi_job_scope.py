from __future__ import annotations

import json

from conftest import build_pdf_bytes, wait_for


def upload_resume(client, filename: str, lines: list[str]) -> str:
    response = client.post("/api/resumes/upload", files={"files": (filename, build_pdf_bytes(lines), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


def flatten_evaluations(resumes: list[dict], job_id: str) -> list[dict]:
    rows = []
    for resume in resumes:
        for evaluation in resume.get("evaluations", []):
            if evaluation["job_id"] == job_id:
                rows.append(
                    {
                        **evaluation,
                        "resume_id": resume["id"],
                        "candidate_name": (resume.get("parsed_data") or {}).get("name") or resume["filename"],
                    }
                )
    rows.sort(key=lambda item: item["match_score"] or 0, reverse=True)
    return rows


def stream_chat(client, message: str, **extra_payload) -> str:
    chunks: list[str] = []
    with client.stream("POST", "/api/chat/", json={"message": message, "history": [], **extra_payload}) as response:
        assert response.status_code == 200, response.text
        for line in response.iter_lines():
            if not line or not line.startswith("data: "):
                continue
            payload = json.loads(line.replace("data: ", "", 1))
            if payload["type"] == "text_delta":
                chunks.append(payload["text"])
    return "".join(chunks)


def test_single_resume_analysis_requires_explicit_job_scope(client):
    resume_id = upload_resume(
        client,
        "scope_candidate.pdf",
        [
            "Scope Candidate",
            "scope@example.com | +1 555 011 2000 | Remote",
            "Summary",
            "Backend engineer focused on Python, FastAPI, and AWS delivery.",
            "Skills",
            "Python, FastAPI, AWS, Docker",
        ],
    )
    wait_for(client, lambda: client.get(f"/api/resumes/{resume_id}").json() if client.get(f"/api/resumes/{resume_id}").json()["parse_status"] == "done" else None)

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Scoped Backend Role",
            "description_text": "Need Python and AWS depth.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": ["FastAPI"],
            "is_active": True,
        },
    ).json()
    other_job = client.post(
        "/api/jobs/",
        json={
            "title": "Scoped Frontend Role",
            "description_text": "Need React and TypeScript depth.",
            "required_skills": ["React", "TypeScript"],
            "preferred_skills": ["Accessibility"],
            "is_active": True,
        },
    ).json()

    unscoped = client.post(f"/api/analyze/resume/{resume_id}", json={})
    assert unscoped.status_code == 400

    scoped = client.post(f"/api/analyze/resume/{resume_id}", json={"job_id": job["id"]})
    assert scoped.status_code == 200, scoped.text

    evaluated = wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(flatten_evaluations(client.get("/api/resumes/").json(), job["id"])) == 1
        and flatten_evaluations(client.get("/api/resumes/").json(), job["id"])[0]["status"] == "complete"
        else None,
    )
    assert flatten_evaluations(evaluated, job["id"])[0]["candidate_name"] == "Scope Candidate"
    assert flatten_evaluations(evaluated, other_job["id"]) == []


def test_multi_job_analysis_stays_scoped_in_analytics_and_chat(client):
    sarah_id = upload_resume(
        client,
        "sarah_backend.pdf",
        [
            "Sarah Chen",
            "sarah@example.com | +1 555 200 1000 | Vancouver, BC",
            "Summary",
            "Senior platform engineer with Python, FastAPI, AWS, Docker, and Kubernetes experience.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Kubernetes",
        ],
    )
    maya_id = upload_resume(
        client,
        "maya_frontend.pdf",
        [
            "Maya Patel",
            "maya@example.com | +1 555 900 1111 | Seattle, WA",
            "Summary",
            "Frontend engineer with React, TypeScript, design systems, and analytics dashboard experience.",
            "Skills",
            "React, TypeScript, JavaScript, Design Systems, Accessibility",
        ],
    )

    wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(client.get("/api/resumes/").json()) == 2
        and all(resume["parse_status"] == "done" for resume in client.get("/api/resumes/").json())
        else None,
    )

    backend_job = client.post(
        "/api/jobs/",
        json={
            "title": "Senior Python Platform Engineer",
            "description_text": "Own Python and FastAPI backend services plus AWS infrastructure.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": ["Docker"],
            "is_active": True,
        },
    ).json()
    frontend_job = client.post(
        "/api/jobs/",
        json={
            "title": "Senior Frontend Engineer",
            "description_text": "Lead React, TypeScript, design systems, and analytics UX.",
            "required_skills": ["React", "TypeScript", "Design Systems"],
            "preferred_skills": ["Accessibility"],
            "is_active": True,
        },
    ).json()

    for job_id in [backend_job["id"], frontend_job["id"]]:
        response = client.post(f"/api/analyze/job/{job_id}", json={"resume_ids": [sarah_id, maya_id]})
        assert response.status_code == 200, response.text

    evaluated = wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(flatten_evaluations(client.get("/api/resumes/").json(), backend_job["id"])) == 2
        and len(flatten_evaluations(client.get("/api/resumes/").json(), frontend_job["id"])) == 2
        and all(
            evaluation["status"] == "complete"
            for evaluation in flatten_evaluations(client.get("/api/resumes/").json(), backend_job["id"])
            + flatten_evaluations(client.get("/api/resumes/").json(), frontend_job["id"])
        )
        else None,
        attempts=80,
    )

    backend_evaluations = flatten_evaluations(evaluated, backend_job["id"])
    frontend_evaluations = flatten_evaluations(evaluated, frontend_job["id"])
    backend_scores = {row["candidate_name"]: row["match_score"] for row in backend_evaluations}
    frontend_scores = {row["candidate_name"]: row["match_score"] for row in frontend_evaluations}
    assert backend_evaluations[0]["candidate_name"] == "Sarah Chen"
    assert frontend_evaluations[0]["candidate_name"] == "Maya Patel"
    assert backend_scores["Sarah Chen"] > frontend_scores["Sarah Chen"]
    assert frontend_scores["Maya Patel"] > backend_scores["Maya Patel"]

    backend_overview = client.get("/api/analytics/overview", params={"job_id": backend_job["id"]}).json()
    frontend_overview = client.get("/api/analytics/overview", params={"job_id": frontend_job["id"]}).json()
    assert backend_overview["total_jobs"] == 1
    assert frontend_overview["total_jobs"] == 1
    assert backend_overview["completed_evaluations"] == 2
    assert frontend_overview["completed_evaluations"] == 2

    backend_requirements = stream_chat(client, "What are the required skills for the current role?", selected_job_id=backend_job["id"])
    frontend_requirements = stream_chat(client, "What are the required skills for the current role?", selected_job_id=frontend_job["id"])
    assert "Python" in backend_requirements and "FastAPI" in backend_requirements
    assert "React" in frontend_requirements and "TypeScript" in frontend_requirements

    weakness_summary = stream_chat(
        client,
        "Summarize the weaknesses of the current top-ranked candidate",
        selected_job_id=backend_job["id"],
    )
    assert "Weakness summary" in weakness_summary
    assert "Senior Python Platform Engineer" in weakness_summary

    scoped_search = stream_chat(
        client,
        "Show me candidates with Python",
        selected_job_id=backend_job["id"],
        selected_resume_id=sarah_id,
    )
    assert "Matching candidates for Senior Python Platform Engineer" in scoped_search
    assert "Sarah Chen" in scoped_search


def test_invalid_chat_scope_does_not_fallback_to_latest_job(client):
    backend_job = client.post(
        "/api/jobs/",
        json={
            "title": "Fallback Backend Role",
            "description_text": "Need Python and FastAPI.",
            "required_skills": ["Python", "FastAPI"],
            "preferred_skills": ["AWS"],
            "is_active": True,
        },
    ).json()
    client.post(
        "/api/jobs/",
        json={
            "title": "Fallback Frontend Role",
            "description_text": "Need React and TypeScript.",
            "required_skills": ["React", "TypeScript"],
            "preferred_skills": ["Accessibility"],
            "is_active": True,
        },
    ).json()

    answer = stream_chat(
        client,
        "What are the required skills for the current role?",
        selected_job_id="missing-job",
    )
    assert "No role is selected yet." in answer
    assert backend_job["title"] not in answer


def test_resume_library_exposes_unassigned_and_multi_role_state(client):
    unassigned_resume_id = upload_resume(
        client,
        "unassigned_candidate.pdf",
        [
            "Library Only",
            "library@example.com | +1 555 101 2000 | Remote",
            "Summary",
            "Generalist engineer kept in the library before role assignment.",
            "Skills",
            "Python, SQL",
        ],
    )
    assigned_resume_id = upload_resume(
        client,
        "assigned_candidate.pdf",
        [
            "Assigned Candidate",
            "assigned@example.com | +1 555 101 2001 | Remote",
            "Summary",
            "Candidate assigned to multiple active roles.",
            "Skills",
            "Python, React, AWS",
        ],
    )

    wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(client.get("/api/resumes/").json()) == 2
        and all(item["parse_status"] == "done" for item in client.get("/api/resumes/").json())
        else None,
    )

    backend_job = client.post(
        "/api/jobs/",
        json={
            "title": "Library Backend Role",
            "description_text": "Need Python and AWS depth.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": ["Docker"],
            "is_active": True,
        },
    ).json()
    frontend_job = client.post(
        "/api/jobs/",
        json={
            "title": "Library Frontend Role",
            "description_text": "Need React and UI systems depth.",
            "required_skills": ["React"],
            "preferred_skills": ["Accessibility"],
            "is_active": True,
        },
    ).json()

    client.post(
        f"/api/jobs/{backend_job['id']}/candidates/",
        json={"resume_ids": [assigned_resume_id], "source": "library"},
    ).raise_for_status()
    client.post(
        f"/api/jobs/{frontend_job['id']}/candidates/",
        json={"resume_ids": [assigned_resume_id], "source": "library"},
    ).raise_for_status()

    resumes = client.get("/api/resumes/").json()
    by_id = {resume["id"]: resume for resume in resumes}

    assert by_id[unassigned_resume_id]["active_role_count"] == 0
    assert by_id[unassigned_resume_id]["active_roles"] == []

    assigned_roles = by_id[assigned_resume_id]["active_roles"]
    assert by_id[assigned_resume_id]["active_role_count"] == 2
    assert {role["job_title"] for role in assigned_roles} == {
        backend_job["title"],
        frontend_job["title"],
    }
