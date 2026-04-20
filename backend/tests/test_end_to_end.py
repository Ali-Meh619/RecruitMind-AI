from __future__ import annotations

import json

from conftest import build_pdf_bytes, wait_for


def upload_resume(client, filename: str, lines: list[str]) -> str:
    response = client.post(
        "/api/resumes/upload",
        files={"files": (filename, build_pdf_bytes(lines), "application/pdf")},
    )
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


def flatten_evaluations(resumes: list[dict], job_id: str) -> list[dict]:
    results = []
    for resume in resumes:
        for evaluation in resume.get("evaluations", []):
            if evaluation["job_id"] == job_id:
                results.append(
                    {
                        **evaluation,
                        "resume_id": resume["id"],
                        "candidate_name": (resume.get("parsed_data") or {}).get("name"),
                    }
                )
    return results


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


def test_full_recruitmind_flow_with_adversarial_resumes(client):
    sarah_id = upload_resume(
        client,
        "sarah_chen.pdf",
        [
            "Sarah Chen",
            "sarah@example.com | +1 555 200 1000 | Vancouver, BC",
            "Summary",
            "Senior platform engineer with 8 years of experience shipping Python, FastAPI, AWS, Docker, and Kubernetes systems.",
            "Experience",
            "Nimbus Labs 2021-2025 Senior Platform Engineer led API platform modernization and mentored 4 engineers.",
            "Northstar Cloud 2017-2021 Software Engineer built Python services, AWS infrastructure, and Docker delivery workflows.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Kubernetes, SQL, Leadership, Mentoring",
            "Education",
            "Bachelor of Computer Science",
        ],
    )
    bob_id = upload_resume(
        client,
        "bob_keyword_stuffing.pdf",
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
            "Education",
            "Diploma in Information Systems",
        ],
    )
    maya_id = upload_resume(
        client,
        "maya_frontend.pdf",
        [
            "Maya Patel",
            "maya@example.com | +1 555 900 1111 | Seattle, WA",
            "Summary",
            "Frontend engineer with 6 years of experience in React, TypeScript, design systems, and product delivery.",
            "Experience",
            "Orbit UI 2020-2025 Senior Frontend Engineer led React design system and analytics dashboards.",
            "Spark Web 2018-2020 Frontend Engineer shipped TypeScript interfaces and testing practices.",
            "Skills",
            "React, TypeScript, JavaScript, Design Systems, CSS, Accessibility",
            "Education",
            "Bachelor of Software Engineering",
        ],
    )

    parsed_resumes = wait_for(
        client,
        lambda: [
            resume
            for resume in client.get("/api/resumes/").json()
            if resume["parse_status"] == "done"
        ]
        if len(client.get("/api/resumes/").json()) == 3 and all(
            resume["parse_status"] == "done" for resume in client.get("/api/resumes/").json()
        )
        else None,
    )
    assert {resume["id"] for resume in parsed_resumes} == {sarah_id, bob_id, maya_id}

    job_response = client.post(
        "/api/jobs/",
        json={
            "title": "Senior Python Platform Engineer",
            "department": "Platform",
            "seniority_level": "Senior",
            "description_text": "Build backend services in Python and FastAPI, own AWS infrastructure, containerized delivery, and team mentorship.",
            "required_skills": ["Python", "FastAPI", "AWS", "Docker"],
            "preferred_skills": ["Kubernetes", "Leadership"],
            "is_active": True,
        },
    )
    assert job_response.status_code == 200, job_response.text
    job = job_response.json()

    analyze_response = client.post(
        f"/api/analyze/job/{job['id']}",
        json={"resume_ids": [sarah_id, bob_id, maya_id], "additional_prompt": "Be strict about evidence quality and anomaly detection."},
    )
    assert analyze_response.status_code == 200, analyze_response.text

    evaluated_resumes = wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if len(flatten_evaluations(client.get("/api/resumes/").json(), job["id"])) == 3
        and all(
            evaluation["status"] == "complete"
            for evaluation in flatten_evaluations(client.get("/api/resumes/").json(), job["id"])
        )
        else None,
        attempts=80,
    )

    evaluations = sorted(flatten_evaluations(evaluated_resumes, job["id"]), key=lambda item: item["match_score"], reverse=True)
    assert evaluations[0]["candidate_name"] == "Sarah Chen"
    assert evaluations[0]["match_score"] > evaluations[-1]["match_score"]

    bob_evaluation = next(item for item in evaluations if item["candidate_name"] == "Bob Stone")
    assert any("Missing phone" in anomaly or "gap" in anomaly.lower() or "keyword stuffing" in anomaly.lower() for anomaly in bob_evaluation["anomalies"])
    assert bob_evaluation["reviewer_status"] == "flagged"

    compare_response = client.post(
        "/api/analyze/compare",
        json={"job_id": job["id"], "resume_ids": [sarah_id, bob_id, maya_id]},
    )
    assert compare_response.status_code == 200
    assert compare_response.json()["candidates"][0]["candidate_name"] == "Sarah Chen"

    approve_response = client.post(
        "/api/reviews/",
        json={
            "evaluation_id": evaluations[0]["id"],
            "decision": "approved",
            "reviewer_note": "Clear top fit for interview loop.",
            "reviewer_id": "human_reviewer",
        },
    )
    assert approve_response.status_code == 200

    rerun_response = client.post(f"/api/analyze/resume/{sarah_id}", json={"job_id": job["id"]})
    assert rerun_response.status_code == 200
    sarah_after_rerun = wait_for(
        client,
        lambda: next(
            (
                item
                for item in flatten_evaluations(client.get("/api/resumes/").json(), job["id"])
                if item["candidate_name"] == "Sarah Chen"
            ),
            None,
        ),
    )
    assert sarah_after_rerun["reviewer_status"] == "approved"

    needs_more_response = client.post(
        "/api/reviews/",
        json={
            "evaluation_id": bob_evaluation["id"],
            "decision": "needs_more",
            "reviewer_note": "Investigate the suspicious gap and keyword density.",
            "additional_analysis_prompt": "Focus on timeline consistency and real production depth.",
            "reviewer_id": "human_reviewer",
        },
    )
    assert needs_more_response.status_code == 200

    audit_log = client.get("/api/reviews/audit-log").json()
    actions = {entry["action"] for entry in audit_log}
    assert "approved" in actions
    assert "needs_more" in actions

    chat_answer = stream_chat(client, "Show me candidates with Python and 5+ years experience", selected_job_id=job["id"])
    assert "Sarah" in chat_answer

    approved_reviews_before = len([review for review in client.get("/api/reviews/").json() if review["decision"] == "approved"])
    bulk_preview_answer = stream_chat(client, "Approve all candidates above 85%", selected_job_id=job["id"])
    assert "confirm approve above 85" in bulk_preview_answer
    bulk_approval_answer = stream_chat(client, "confirm approve above 85", selected_job_id=job["id"])
    assert "Confirmed." in bulk_approval_answer
    approved_reviews_after_first = len([review for review in client.get("/api/reviews/").json() if review["decision"] == "approved"])
    assert approved_reviews_after_first >= approved_reviews_before

    repeat_preview_answer = stream_chat(client, "Approve all candidates above 85%", selected_job_id=job["id"])
    assert "confirm approve above 85" in repeat_preview_answer
    repeat_bulk_answer = stream_chat(client, "confirm approve above 85", selected_job_id=job["id"])
    assert "Confirmed." in repeat_bulk_answer
    approved_reviews_after_second = len([review for review in client.get("/api/reviews/").json() if review["decision"] == "approved"])
    assert approved_reviews_after_second == approved_reviews_after_first

    overview = client.get("/api/analytics/overview").json()
    assert overview["total_resumes"] == 3
    assert overview["completed_evaluations"] >= 3
    assert overview["approval_rate"] <= 1
    assert overview["anomaly_flag_count"] >= 1

    score_distribution = client.get(f"/api/analytics/scores/{job['id']}").json()
    assert score_distribution
