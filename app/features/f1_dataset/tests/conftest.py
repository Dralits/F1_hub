"""Fixtures for the f1_dataset tests.

``data/`` holds small Grand Prix CSV files: two valid ones, of different
races, and one that breaks several rules.
"""

import io
from pathlib import Path

import pytest

from app.features.auth.repositories import UserRepository
from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService
from app.features.fakenodo.tests.conftest import RequestsThroughTestClient

DATA = Path(__file__).parent / "data"
FAKENODO_API = "http://localhost:5000/fakenodo/api/deposit/depositions"


def data_file(name: str) -> bytes:
    return (DATA / name).read_bytes()


@pytest.fixture
def uploads(monkeypatch, tmp_path):
    """Keep uploads (temp folders and dataset folders) under ``tmp_path``.

    Two variables point at the uploads folder and both are set: the temp
    folders and ZenodoService.upload_file use UPLOADS_DIR (splent's
    uploads_folder_name(), "uploads" relative to the working directory by
    default), while the dataset folders use WORKING_DIR/uploads. They agree
    in the containers, where the app runs from WORKING_DIR.
    """
    folder = tmp_path / "uploads"
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    monkeypatch.setenv("UPLOADS_DIR", str(folder))
    return folder


@pytest.fixture
def fakenodo(test_client, monkeypatch):
    """Point ZenodoService at a clean fakenodo served by ``test_client``.

    Same setup as dataset's edit tests: the real ZenodoService, its HTTP
    calls answered by fakenodo through the Flask test client.
    """
    monkeypatch.setenv("ZENODO_API_URL", FAKENODO_API)
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN", raising=False)
    test_client.application.extensions["fakenodo"] = FakenodoService(FakenodoRepository())
    client = test_client.application.test_client()
    monkeypatch.setattr("app.features.zenodo.services.requests", RequestsThroughTestClient(client))
    return client


def signup(test_client, email="driver@example.com") -> int:
    """Register a user, which leaves them logged in. Returns their id."""
    response = test_client.post(
        "/signup/",
        data={"email": email, "password": "secret123", "name": "Fernando", "surname": "Alonso"},
    )
    assert response.status_code in (302, 303)
    with test_client.application.app_context():
        return UserRepository().get_by_email(email).id


def stage(test_client, name: str, content: bytes):
    """Drop a file on the F1 upload page's Dropzone."""
    return test_client.post(
        "/f1_dataset/file/upload",
        data={"file": (io.BytesIO(content), name)},
        content_type="multipart/form-data",
    )
