from __future__ import annotations

import json

from conftest import build_pdf_bytes, wait_for


def upload_resume(client, filename: str, lines: list[str]) -> str:
    response = client.post("/api/resumes/upload", files={"files": (filename, build_pdf_bytes(lines), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


def stream_chat_with_meta(client, message: str, **extra_payload) -> tuple[str, dict]:
    chunks: list[str] = []
    done_payload: dict = {}
    with client.stream("POST", "/api/chat/", json={"message": message, "history": [], **extra_payload}) as response:
        assert response.status_code == 200, response.text
        for line in response.iter_lines():
            if not line or not line.startswith("data: "):
                continue
            payload = json.loads(line.replace("data: ", "", 1))
            if payload["type"] == "text_delta":
                chunks.append(payload["text"])
            if payload["type"] == "done":
                done_payload = payload
    return "".join(chunks), done_payload


def test_role_candidate_pool_and_analysis_runs_are_explicit(client):
    sarah_id = upload_resume(
        client,
        "sarah_role_pool.pdf",
        [
            "Sarah Chen",
            "sarah@example.com | +1 555 200 1000 | Vancouver, BC",
            "Summary",
            "Senior platform engineer with Python, FastAPI, AWS, and Docker experience.",
            "Skills",
            "Python, FastAPI, AWS, Docker",
        ],
    )
    dana_id = upload_resume(
        client,
        "dana_role_pool.pdf",
        [
            "Dana Sosa",
            "dana@example.com | +1 555 123 3333 | Austin, TX",
            "Summary",
            "Cloud platform engineer with Kubernetes, AWS, Terraform, and Python.",
            "Skills",
            "Kubernetes, AWS, Docker, Terraform, Python",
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
            "title": "Role Pool Test",
            "description_text": "Need Python, AWS, and Docker depth.",
            "required_skills": ["Python", "AWS", "Docker"],
            "preferred_skills": ["FastAPI"],
            "is_active": True,
        },
    ).json()

    empty_run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={})
    assert empty_run.status_code == 400

    add_candidates = client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [sarah_id, dana_id], "source": "library"},
    )
    assert add_candidates.status_code == 200, add_candidates.text
    assert len(add_candidates.json()) == 2

    listed_candidates = client.get(f"/api/jobs/{job['id']}/candidates/").json()
    assert len(listed_candidates) == 2
    assert {candidate["resume_id"] for candidate in listed_candidates} == {sarah_id, dana_id}

    run = client.post(
        f"/api/jobs/{job['id']}/analysis-runs/",
        json={"additional_prompt": "Be strict about evidence quality."},
    ).json()
    assert run["status"] == "queued"
    assert run["total_candidates"] == 2

    completed_run = wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        and all(
            item["status"] in {"completed", "error"}
            for item in client.get(f"/api/analysis-runs/{run['id']}").json()["items"]
        )
        else None,
        attempts=80,
    )
    assert completed_run["completed_candidates"] == 2
    assert all(item["snapshot_json"] for item in completed_run["items"])

    refreshed_candidates = client.get(f"/api/jobs/{job['id']}/candidates/").json()
    assert all(candidate["latest_evaluation"] for candidate in refreshed_candidates)
    assert all(candidate["latest_evaluation"]["dimension_scores"] for candidate in refreshed_candidates)

    overview_before = client.get("/api/analytics/overview", params={"job_id": job["id"]}).json()
    skills_before = client.get("/api/analytics/skills", params={"job_id": job["id"]}).json()
    scores_before = client.get(f"/api/analytics/scores/{job['id']}").json()
    assert overview_before["completed_evaluations"] == 2
    assert sum(bucket["count"] for bucket in scores_before) == 2
    assert next(item["frequency"] for item in skills_before if item["skill"] == "python") == 2

    removal = client.delete(f"/api/jobs/{job['id']}/candidates/{refreshed_candidates[0]['id']}")
    assert removal.status_code == 200, removal.text

    active_candidates = client.get(f"/api/jobs/{job['id']}/candidates/").json()
    compare_after_removal = client.post(
        "/api/analyze/compare",
        json={"job_id": job["id"], "resume_ids": [sarah_id, dana_id]},
    )
    assert compare_after_removal.status_code == 200
    assert {candidate["resume_id"] for candidate in compare_after_removal.json()["candidates"]} == {
        candidate["resume_id"] for candidate in active_candidates
    }

    overview_after = client.get("/api/analytics/overview", params={"job_id": job["id"]}).json()
    skills_after = client.get("/api/analytics/skills", params={"job_id": job["id"]}).json()
    scores_after = client.get(f"/api/analytics/scores/{job['id']}").json()
    assert overview_after["completed_evaluations"] == 1
    assert sum(bucket["count"] for bucket in scores_after) == 1
    assert next(item["frequency"] for item in skills_after if item["skill"] == "python") == 1


def test_conversations_persist_scope_turns_and_general_mode(client):
    resume_id = upload_resume(
        client,
        "conversation_candidate.pdf",
        [
            "Avery Quinn",
            "avery@example.com | +1 555 111 2222 | Remote",
            "Summary",
            "Backend engineer with Python, FastAPI, AWS, and delivery ownership.",
            "Skills",
            "Python, FastAPI, AWS, Docker",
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
            "title": "Conversation Memory Role",
            "description_text": "Need Python, FastAPI, AWS, and architecture ownership.",
            "required_skills": ["Python", "FastAPI", "AWS"],
            "preferred_skills": ["Docker"],
            "is_active": True,
        },
    ).json()

    client.post(f"/api/jobs/{job['id']}/candidates/", json={"resume_ids": [resume_id], "source": "library"}).raise_for_status()
    run = client.post(f"/api/jobs/{job['id']}/analysis-runs/", json={}).json()
    wait_for(
        client,
        lambda: client.get(f"/api/analysis-runs/{run['id']}").json()
        if client.get(f"/api/analysis-runs/{run['id']}").json()["status"] in {"completed", "partial"}
        else None,
        attempts=80,
    )

    conversation = client.post(
        "/api/conversations/",
        json={"job_id": job["id"], "resume_id": resume_id, "title": "Avery review thread"},
    ).json()
    assert conversation["job_id"] == job["id"]

    suggestions = client.get(
        "/api/chat/suggestions",
        params={"operating_mode": "plan", "job_id": job["id"], "resume_id": resume_id},
    ).json()
    assert any(playbook["id"] == "shortlist_review" for playbook in suggestions["playbooks"])
    assert any(job["title"] in suggestion for suggestion in suggestions["suggestions"])

    answer_one, done_one = stream_chat_with_meta(
        client,
        "What are the required skills for the current role?",
        conversation_id=conversation["id"],
        selected_job_id=job["id"],
        selected_resume_id=resume_id,
        operating_mode="plan",
        playbook_id="role_intake",
    )
    assert "Python" in answer_one and "FastAPI" in answer_one
    assert done_one["conversation_id"] == conversation["id"]
    assert done_one["operating_mode"] == "plan"

    answer_two, done_two = stream_chat_with_meta(
        client,
        "Summarize the weaknesses of the current top-ranked candidate",
        conversation_id=conversation["id"],
        selected_job_id=job["id"],
        selected_resume_id=resume_id,
    )
    assert "Weakness summary" in answer_two
    assert done_two["conversation_id"] == conversation["id"]

    general_answer, done_three = stream_chat_with_meta(
        client,
        "What is recursion?",
        conversation_id=conversation["id"],
        selected_job_id=job["id"],
    )
    assert general_answer
    assert done_three["answer_mode"] == "general"
    assert "General mode:" not in general_answer

    persisted = client.get(f"/api/conversations/{conversation['id']}").json()
    assert persisted["job_id"] == job["id"]
    assert len(persisted["turns"]) == 6
    assert persisted["turns"][0]["metadata_json"]["operating_mode"] == "plan"
    assert persisted["turns"][0]["metadata_json"]["playbook_id"] == "role_intake"
    assert persisted["turns"][1]["metadata_json"]["operating_mode"] == "plan"
    assert persisted["turns"][1]["metadata_json"]["playbook_id"] == "role_intake"
    assert persisted["turns"][-1]["answer_mode"] == "general"

    listed = client.get("/api/conversations/", params={"job_id": job["id"]}).json()
    assert any(item["id"] == conversation["id"] for item in listed)


def test_scoped_monitor_prompts_stay_in_recruiting_mode(client):
    resume_id = upload_resume(
        client,
        "monitor_candidate.pdf",
        [
            "Jordan Hale",
            "jordan@example.com | +1 555 333 2222 | Remote",
            "Summary",
            "Platform engineer with Python, AWS, and delivery ownership.",
            "Skills",
            "Python, AWS, Docker",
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
            "title": "Monitor Scope Role",
            "description_text": "Need Python and AWS depth for a growing platform team.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": ["Docker"],
            "is_active": True,
        },
    ).json()

    client.post(
        f"/api/jobs/{job['id']}/candidates/",
        json={"resume_ids": [resume_id], "source": "library"},
    ).raise_for_status()

    answer, done_payload = stream_chat_with_meta(
        client,
        "What should I monitor daily?",
        selected_job_id=job["id"],
        operating_mode="monitor",
    )
    assert "Monitor" in answer or job["title"] in answer
    assert done_payload["answer_mode"] == "recruiting"
    assert done_payload["operating_mode"] == "monitor"


def test_smalltalk_does_not_turn_into_a_scoped_plan(client):
    resume_id = upload_resume(
        client,
        "smalltalk_candidate.pdf",
        [
            "Bob Browser",
            "bob@example.com | +1 555 444 2222 | Remote",
            "Summary",
            "Platform engineer with Python, Docker, and AWS exposure.",
            "Skills",
            "Python, Docker, AWS",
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
            "title": "Principal MLOps Engineer",
            "description_text": "Need Kubernetes, Terraform, GPU serving, MLflow, and platform ownership.",
            "required_skills": ["Kubernetes", "Terraform", "MLflow"],
            "preferred_skills": ["AWS"],
            "is_active": True,
        },
    ).json()

    answer, done_payload = stream_chat_with_meta(
        client,
        "Hello",
        selected_job_id=job["id"],
        selected_resume_id=resume_id,
        operating_mode="plan",
    )
    assert "Hello" in answer
    assert "Plan for" not in answer
    assert "next decision" not in answer
    assert done_payload["answer_mode"] == "general"
    assert done_payload["operating_mode"] == "plan"


def test_general_question_with_selected_scope_stays_general(client):
    resume_id = upload_resume(
        client,
        "general_scope_candidate.pdf",
        [
            "Nina Scope",
            "nina@example.com | +1 555 884 2200 | Remote",
            "Summary",
            "Applied engineer with Python, APIs, and platform experience.",
            "Skills",
            "Python, APIs, AWS",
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
            "title": "General Scope Role",
            "description_text": "Need Python and systems thinking.",
            "required_skills": ["Python"],
            "preferred_skills": ["AWS"],
            "is_active": True,
        },
    ).json()

    answer, done_payload = stream_chat_with_meta(
        client,
        "What is recursion?",
        selected_job_id=job["id"],
        selected_resume_id=resume_id,
        operating_mode="plan",
    )
    assert "General mode:" not in answer
    assert "Plan for" not in answer
    assert "Nina Scope" not in answer
    assert done_payload["answer_mode"] == "general"
    assert done_payload["operating_mode"] == "plan"


def test_analysis_run_scope_dedupes_resume_ids(client):
    resume_id = upload_resume(
        client,
        "dedupe_scope.pdf",
        [
            "Jamie Scope",
            "jamie@example.com | +1 555 440 2200 | Remote",
            "Summary",
            "Platform engineer with Python and AWS depth.",
            "Skills",
            "Python, AWS, Docker",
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
            "title": "Analysis Dedupe Role",
            "description_text": "Need Python and AWS depth.",
            "required_skills": ["Python", "AWS"],
            "preferred_skills": ["Docker"],
            "is_active": True,
        },
    ).json()

    run_response = client.post(
        f"/api/jobs/{job['id']}/analysis-runs/",
        json={"resume_ids": [resume_id, resume_id], "trigger": "single_candidate"},
    )
    assert run_response.status_code == 200, run_response.text
    assert run_response.json()["total_candidates"] == 1
    assert [item["resume_id"] for item in run_response.json()["items"]] == [resume_id]

    invalid_compare = client.post(
        "/api/analyze/compare",
        json={"job_id": "missing-job", "resume_ids": [resume_id]},
    )
    assert invalid_compare.status_code == 404


def test_delete_conversation(client):
    created = client.post("/api/conversations/", json={"title": "To delete"}).json()
    cid = created["id"]
    deleted = client.delete(f"/api/conversations/{cid}")
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    assert client.get(f"/api/conversations/{cid}").status_code == 404
