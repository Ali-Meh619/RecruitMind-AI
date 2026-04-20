from __future__ import annotations

from pathlib import Path

from conftest import build_pdf_bytes, wait_for

from app.db import SessionLocal
from app.models import Resume


def test_failed_upload_preserves_extracted_data_and_allows_retry_endpoint_recovery(client, monkeypatch):
    services = client.app.state.services
    original_upsert = services.vector_store.upsert_records

    def broken_upsert(records):
        raise FileNotFoundError("vector index missing")

    monkeypatch.setattr(services.vector_store, "upsert_records", broken_upsert)
    pdf_bytes = build_pdf_bytes(
        [
            "Retry Candidate",
            "retry@example.com | +1 555 200 1111 | Remote",
            "Summary",
            "Python platform engineer with strong FastAPI and AWS experience.",
            "Skills",
            "Python, FastAPI, AWS, Docker",
        ]
    )
    response = client.post("/api/resumes/upload", files={"files": ("retry_candidate.pdf", pdf_bytes, "application/pdf")})
    assert response.status_code == 200, response.text
    resume_id = response.json()[0]["id"]

    def failed_resume():
        payload = client.get(f"/api/resumes/{resume_id}").json()
        return payload if payload["parse_status"] == "failed" else None

    failed = wait_for(client, failed_resume)
    assert "vector index missing" in failed["parse_error"]

    db = SessionLocal()
    try:
        stored_resume = db.get(Resume, resume_id)
        assert stored_resume is not None
        assert stored_resume.raw_text
        assert stored_resume.parsed_data["name"] == "Retry Candidate"
    finally:
        db.close()

    monkeypatch.setattr(services.vector_store, "upsert_records", original_upsert)
    retry_response = client.post(f"/api/resumes/{resume_id}/retry")
    assert retry_response.status_code == 200, retry_response.text

    def completed_resume():
        payload = client.get(f"/api/resumes/{resume_id}").json()
        return payload if payload["parse_status"] == "done" else None

    completed = wait_for(client, completed_resume)
    assert completed["parse_error"] is None
    assert completed["parsed_data"]["name"] == "Retry Candidate"


def test_blank_pdf_is_marked_as_needing_ocr(client):
    pdf_bytes = build_pdf_bytes([])
    response = client.post("/api/resumes/upload", files={"files": ("scanned_resume.PDF", pdf_bytes, "application/pdf")})
    assert response.status_code == 200, response.text
    resume_id = response.json()[0]["id"]

    def needs_ocr_resume():
        payload = client.get(f"/api/resumes/{resume_id}").json()
        return payload if payload["parse_status"] == "needs_ocr" else None

    result = wait_for(client, needs_ocr_resume)
    assert "extractable text" in result["parse_error"]

    reupload = client.post("/api/resumes/upload", files={"files": ("scanned_resume.PDF", pdf_bytes, "application/pdf")})
    assert reupload.status_code == 200, reupload.text
    assert reupload.json()[0]["id"] == resume_id


def test_upload_batch_rejects_all_files_when_any_file_is_invalid(client):
    valid_pdf = build_pdf_bytes(
        [
            "Batch Candidate",
            "batch@example.com | +1 555 222 1212 | Remote",
            "Summary",
            "Platform engineer with Python and AWS experience.",
            "Skills",
            "Python, AWS",
        ]
    )

    response = client.post(
        "/api/resumes/upload",
        files=[
            ("files", ("valid_resume.pdf", valid_pdf, "application/pdf")),
            ("files", ("notes.pdf", b"not a pdf", "application/pdf")),
        ],
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "notes.pdf is not a valid PDF"
    assert client.get("/api/resumes/").json() == []


def test_resume_pdf_endpoint_recovers_from_stale_path_and_handles_missing_storage(client):
    pdf_bytes = build_pdf_bytes(
        [
            "PDF Candidate",
            "pdf@example.com | +1 555 333 1212 | Remote",
            "Summary",
            "Python engineer with FastAPI and AWS experience.",
            "Skills",
            "Python, FastAPI, AWS",
        ]
    )
    response = client.post("/api/resumes/upload", files={"files": ("pdf_candidate.PDF", pdf_bytes, "application/pdf")})
    assert response.status_code == 200, response.text
    resume_id = response.json()[0]["id"]

    def completed_resume():
        payload = client.get(f"/api/resumes/{resume_id}").json()
        return payload if payload["parse_status"] == "done" else None

    wait_for(client, completed_resume)

    db = SessionLocal()
    try:
        resume = db.get(Resume, resume_id)
        assert resume is not None
        stored_path = Path(resume.file_path)
        assert stored_path.exists()
        resume.file_path = "x"
        db.commit()
    finally:
        db.close()

    pdf_response = client.get(f"/api/resumes/{resume_id}/pdf")
    assert pdf_response.status_code == 200, pdf_response.text
    assert pdf_response.headers["content-type"] == "application/pdf"

    stored_path.unlink()
    missing_pdf = client.get(f"/api/resumes/{resume_id}/pdf")
    assert missing_pdf.status_code == 404
    assert missing_pdf.json()["detail"] == "Resume PDF is unavailable in storage"

    retry_response = client.post(f"/api/resumes/{resume_id}/retry")
    assert retry_response.status_code == 409
    assert retry_response.json()["detail"] == "Resume file is missing from storage"
