from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


TEST_ROOT = Path(__file__).resolve().parent / "_runtime"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
UPLOAD_DIR = TEST_ROOT / "uploads"
THUMBNAIL_DIR = TEST_ROOT / "thumbnails"
VECTOR_DIR = TEST_ROOT / "vector"
DB_PATH = TEST_ROOT / "recruitmind-test.db"

if BACKEND_ROOT.as_posix() not in sys.path:
    sys.path.insert(0, BACKEND_ROOT.as_posix())

os.environ["LLM_MODE"] = "mock"
os.environ["EMBEDDING_MODE"] = "mock"
os.environ["VECTOR_STORE"] = "memory"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH.as_posix()}"
os.environ["UPLOAD_DIR"] = UPLOAD_DIR.as_posix()
os.environ["THUMBNAIL_DIR"] = THUMBNAIL_DIR.as_posix()
os.environ["VECTOR_DATA_DIR"] = VECTOR_DIR.as_posix()
os.environ["OPENAI_API_KEY"] = ""

from main import app  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.services import build_services  # noqa: E402


def build_pdf_bytes(lines: list[str]) -> bytes:
    from io import BytesIO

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


def wait_for(client: TestClient, predicate, *, attempts: int = 50, sleep_seconds: float = 0.15):
    import time

    for _ in range(attempts):
        result = predicate()
        if result:
            return result
        time.sleep(sleep_seconds)
    raise AssertionError("Condition not met in time")


@pytest.fixture(autouse=True)
def clean_runtime():
    engine.dispose()
    if TEST_ROOT.exists():
        shutil.rmtree(TEST_ROOT)
    TEST_ROOT.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    THUMBNAIL_DIR.mkdir(parents=True, exist_ok=True)
    VECTOR_DIR.mkdir(parents=True, exist_ok=True)
    app.state.services = build_services(get_settings())
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
