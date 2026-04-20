from __future__ import annotations

from conftest import build_pdf_bytes

from app.db import SessionLocal
from app.models import Resume


def test_resume_analysis_requires_completed_parse(client):
    response = client.post(
        "/api/resumes/upload",
        files={
            "files": (
                "pending_resume.pdf",
                build_pdf_bytes(
                    [
                        "Pending Resume",
                        "pending@example.com | +1 555 100 9000 | Remote",
                        "Summary",
                        "Python engineer.",
                    ]
                ),
                "application/pdf",
            )
        },
    )
    assert response.status_code == 200
    resume_id = response.json()[0]["id"]

    db = SessionLocal()
    try:
        resume = db.get(Resume, resume_id)
        resume.parse_status = "processing"
        db.commit()
    finally:
        db.close()

    blocked = client.post(f"/api/analyze/resume/{resume_id}", json={})
    assert blocked.status_code == 409
