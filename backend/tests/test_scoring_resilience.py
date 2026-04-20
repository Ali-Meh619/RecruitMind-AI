from __future__ import annotations

from conftest import build_pdf_bytes, wait_for


def upload(client, filename: str, lines: list[str]) -> str:
    response = client.post(
        "/api/resumes/upload",
        files={"files": (filename, build_pdf_bytes(lines), "application/pdf")},
    )
    assert response.status_code == 200
    return response.json()[0]["id"]


def get_job_evaluations(client, job_id: str) -> list[dict]:
    resumes = client.get("/api/resumes/").json()
    items = []
    for resume in resumes:
        for evaluation in resume.get("evaluations", []):
            if evaluation["job_id"] == job_id:
                items.append(
                    {
                        **evaluation,
                        "candidate_name": (resume.get("parsed_data") or {}).get("name"),
                    }
                )
    return items


def test_skill_synonyms_and_reanalysis_are_stable(client):
    dana_id = upload(
        client,
        "dana_cloud.pdf",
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
    )
    evan_id = upload(
        client,
        "evan_junior.pdf",
        [
            "Evan Park",
            "evan@example.com | +1 555 111 2222 | Remote",
            "Summary",
            "Junior engineer with 2 years of cloud support experience.",
            "Experience",
            "Blue Orbit 2023-2025 Support Engineer used Docker and basic AWS operations.",
            "Skills",
            "AWS, Docker, Support, Monitoring",
        ],
    )
    kira_id = upload(
        client,
        "kira_irrelevant.pdf",
        [
            "Kira Dunn",
            "kira@example.com | +1 555 444 2222 | Boston, MA",
            "Summary",
            "Marketing leader with campaign analytics experience.",
            "Experience",
            "Bright Growth 2018-2025 Marketing Manager owned lifecycle campaigns and analytics.",
            "Skills",
            "Analytics, Communication, Leadership",
        ],
    )

    wait_for(
        client,
        lambda: client.get("/api/resumes/").json()
        if all(resume["parse_status"] == "done" for resume in client.get("/api/resumes/").json())
        else None,
    )

    job = client.post(
        "/api/jobs/",
        json={
            "title": "Cloud Platform Engineer",
            "department": "Infrastructure",
            "seniority_level": "Senior",
            "description_text": "Operate Kubernetes clusters, AWS infrastructure, Docker deployments, and Python automation.",
            "required_skills": ["Kubernetes", "AWS", "Docker"],
            "preferred_skills": ["Python", "Terraform"],
            "is_active": True,
        },
    ).json()

    client.post(f"/api/analyze/job/{job['id']}", json={"resume_ids": [dana_id, evan_id, kira_id]})

    evaluations = wait_for(
        client,
        lambda: get_job_evaluations(client, job["id"])
        if len(get_job_evaluations(client, job["id"])) == 3
        and all(item["status"] == "complete" for item in get_job_evaluations(client, job["id"]))
        else None,
        attempts=80,
    )
    evaluations.sort(key=lambda item: item["match_score"], reverse=True)

    assert evaluations[0]["candidate_name"] == "Dana Sosa"
    assert evaluations[0]["match_score"] > evaluations[1]["match_score"] > evaluations[2]["match_score"]
    assert evaluations[0]["skill_match_detail"]["kubernetes"] in {"matched", "partial"}

    original_score = evaluations[0]["match_score"]
    original_updated_at = evaluations[0]["updated_at"]
    prompt = "Focus on delivery leadership and production scale."

    client.post(
        "/api/reviews/",
        json={
            "evaluation_id": evaluations[0]["id"],
            "decision": "needs_more",
            "reviewer_note": "Re-check delivery ownership.",
            "additional_analysis_prompt": prompt,
            "reviewer_id": "qa_reviewer",
        },
    )

    reanalyzed = wait_for(
        client,
        lambda: next(
            (
                item
                for item in get_job_evaluations(client, job["id"])
                if item["candidate_name"] == "Dana Sosa"
                and item["additional_prompt"] == prompt
                and item["updated_at"] != original_updated_at
            ),
            None,
        ),
        attempts=80,
    )
    assert abs(reanalyzed["match_score"] - original_score) <= 5
    assert reanalyzed["reviewer_status"] in {"pending", "flagged"}
    assert reanalyzed["structured_output"]["pool"]["pool_size"] == 3

    overview = client.get("/api/analytics/overview", params={"job_id": job["id"]}).json()
    score_buckets = client.get(f"/api/analytics/scores/{job['id']}").json()
    assert overview["total_evaluations"] == 3
    assert overview["completed_evaluations"] == 3
    assert sum(bucket["count"] for bucket in score_buckets) == 3
