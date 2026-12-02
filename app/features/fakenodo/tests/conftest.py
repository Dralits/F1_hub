"""Fixtures for fakenodo's tests.

fakenodo keeps no state in the database, so its HTTP tests do not go through
splent_framework's ``test_client`` (which drops and recreates every table
before each test). They use a testing app of their own and give it a fresh
in-memory store per test, so they also run where no MariaDB is available.
"""

from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from app import create_app
from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService


@pytest.fixture(scope="session")
def fakenodo_app():
    return create_app("testing")


@pytest.fixture
def fakenodo_client(fakenodo_app):
    fakenodo_app.extensions["fakenodo"] = FakenodoService(FakenodoRepository())
    with fakenodo_app.test_client() as client:
        yield client


class RequestsThroughTestClient:
    """Stands in for the ``requests`` module, answering from the Flask test client.

    Patched into ``app.features.zenodo.services``, it makes the real
    ``ZenodoService`` talk to fakenodo over HTTP semantics without a server.
    Only the path of each URL matters; the host is whatever ZENODO_API_URL says.
    """

    def __init__(self, client):
        self.client = client
        self.calls = []

    def _send(self, method, url, params=None, headers=None, json=None, data=None, files=None):
        self.calls.append((method, url, dict(params or {})))
        path = urlsplit(url).path
        kwargs = {"query_string": {k: v for k, v in (params or {}).items() if v is not None}}
        if json is not None:
            kwargs["json"] = json
        if files:
            form = dict(data or {})
            for field, handle in files.items():
                form[field] = (handle, getattr(handle, "name", field).replace("\\", "/").rsplit("/", 1)[-1])
            kwargs["data"] = form
            kwargs["content_type"] = "multipart/form-data"
        response = self.client.open(path, method=method, **kwargs)
        return SimpleNamespace(
            status_code=response.status_code,
            json=response.get_json,
            content=response.data,
        )

    def get(self, url, **kwargs):
        return self._send("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self._send("POST", url, **kwargs)

    def put(self, url, **kwargs):
        return self._send("PUT", url, **kwargs)

    def delete(self, url, **kwargs):
        return self._send("DELETE", url, **kwargs)


@pytest.fixture
def zenodo_against_fakenodo(fakenodo_client, monkeypatch):
    """A ZenodoService configured as in development: ZENODO_API_URL at fakenodo, no token."""
    from app.features.zenodo.services import ZenodoService

    monkeypatch.setenv("ZENODO_API_URL", "http://localhost:5000/fakenodo/api/deposit/depositions")
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN", raising=False)
    transport = RequestsThroughTestClient(fakenodo_client)
    monkeypatch.setattr("app.features.zenodo.services.requests", transport)
    service = ZenodoService()
    service.transport = transport
    return service
