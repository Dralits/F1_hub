"""Unit tests for fakenodo's pure helpers — no Flask app, no database."""

import pytest

from app.features.fakenodo.services import DOI_PREFIX, FakenodoError, build_doi, file_signature

pytestmark = pytest.mark.unit


def test_build_doi_is_deterministic_and_mirrors_zenodo():
    assert build_doi(7) == "10.5281/fakenodo.7"
    assert build_doi(7) == build_doi(7)
    assert build_doi(7).startswith(DOI_PREFIX)


def test_file_signature_ignores_order_and_file_ids():
    a = {
        "files": [{"id": "1", "filename": "b.uvl", "checksum": "y"}, {"id": "2", "filename": "a.uvl", "checksum": "x"}]
    }
    b = {
        "files": [{"id": "9", "filename": "a.uvl", "checksum": "x"}, {"id": "8", "filename": "b.uvl", "checksum": "y"}]
    }

    assert file_signature(a) == file_signature(b)


@pytest.mark.parametrize(
    "files",
    [
        [{"id": "1", "filename": "a.uvl", "checksum": "changed"}],
        [{"id": "1", "filename": "renamed.uvl", "checksum": "x"}],
        [{"id": "1", "filename": "a.uvl", "checksum": "x"}, {"id": "2", "filename": "new.uvl", "checksum": "z"}],
        [],
    ],
)
def test_file_signature_changes_with_contents_names_or_count(files):
    original = {"files": [{"id": "1", "filename": "a.uvl", "checksum": "x"}]}

    assert file_signature({"files": files}) != file_signature(original)


def test_fakenodo_error_carries_the_http_status():
    error = FakenodoError(404, "Deposition 1 not found")

    assert error.status == 404
    assert error.message == "Deposition 1 not found"
    assert str(error) == "Deposition 1 not found"
