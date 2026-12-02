"""Service tests for fakenodo: the Zenodo rules it reproduces.

The central one is the versioning rule: editing metadata keeps the DOI,
changing files and publishing mints a new DOI under the same concept DOI.
The service runs on an in-memory store; no app and no database are involved.
"""

import hashlib

import pytest

from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import DRAFT, PUBLISHED, FakenodoError, FakenodoService

pytestmark = pytest.mark.service


@pytest.fixture
def service():
    return FakenodoService(FakenodoRepository())


def _published(service, title="Dataset", files=(("model.uvl", b"features\n    Root\n"),)):
    deposition = service.create_deposition({"title": title})
    for name, content in files:
        service.add_file(deposition["id"], name, content)
    return service.publish(deposition["id"])


# ── creation and drafts ─────────────────────────────────────────────────────


def test_a_new_deposition_is_a_draft_without_doi(service):
    deposition = service.create_deposition({"title": "My dataset"})

    assert deposition["state"] == DRAFT
    assert deposition["submitted"] is False
    assert deposition["doi"] is None
    assert deposition["conceptdoi"] is None
    assert deposition["metadata"] == {"title": "My dataset"}
    assert deposition["version"] == 1
    assert deposition["files"] == []


def test_ids_are_deterministic_and_concept_ids_differ_from_deposition_ids(service):
    first = service.create_deposition({})
    second = service.create_deposition({})

    assert (first["conceptrecid"], first["id"]) == (1, 2)
    assert (second["conceptrecid"], second["id"]) == (3, 4)


def test_create_without_metadata_is_allowed(service):
    assert service.create_deposition()["metadata"] == {}


def test_metadata_must_be_an_object(service):
    with pytest.raises(FakenodoError) as error:
        service.create_deposition(["not", "an", "object"])
    assert error.value.status == 400


def test_add_file_records_name_size_and_md5(service):
    deposition = service.create_deposition({})

    file = service.add_file(deposition["id"], "model.uvl", b"features")

    assert file["filename"] == "model.uvl"
    assert file["filesize"] == len(b"features")
    assert file["checksum"] == hashlib.md5(b"features").hexdigest()
    assert service.get_deposition(deposition["id"])["files"] == [file]


def test_add_file_rejects_a_duplicate_name(service):
    deposition = service.create_deposition({})
    service.add_file(deposition["id"], "model.uvl", b"a")

    with pytest.raises(FakenodoError) as error:
        service.add_file(deposition["id"], "model.uvl", b"b")
    assert error.value.status == 400


def test_add_file_needs_a_name(service):
    deposition = service.create_deposition({})

    with pytest.raises(FakenodoError) as error:
        service.add_file(deposition["id"], "", b"a")
    assert error.value.status == 400


def test_delete_file_removes_it_from_a_draft(service):
    deposition = service.create_deposition({})
    file = service.add_file(deposition["id"], "model.uvl", b"a")

    service.delete_file(deposition["id"], file["id"])

    assert service.get_deposition(deposition["id"])["files"] == []


def test_delete_file_of_an_unknown_file_is_404(service):
    deposition = service.create_deposition({})

    with pytest.raises(FakenodoError) as error:
        service.delete_file(deposition["id"], "nope")
    assert error.value.status == 404


# ── publishing ──────────────────────────────────────────────────────────────


def test_publish_mints_the_doi_and_the_concept_doi(service):
    published = _published(service)

    assert published["state"] == PUBLISHED
    assert published["submitted"] is True
    assert published["doi"] == f"10.5281/fakenodo.{published['id']}"
    assert published["conceptdoi"] == f"10.5281/fakenodo.{published['conceptrecid']}"
    assert published["doi"] != published["conceptdoi"]


def test_publish_needs_at_least_one_file(service):
    deposition = service.create_deposition({})

    with pytest.raises(FakenodoError) as error:
        service.publish(deposition["id"])
    assert error.value.status == 400
    assert service.get_deposition(deposition["id"])["doi"] is None


def test_publish_twice_is_refused(service):
    published = _published(service)

    with pytest.raises(FakenodoError) as error:
        service.publish(published["id"])
    assert error.value.status == 400


def test_files_of_a_published_deposition_cannot_change(service):
    published = _published(service)
    file_id = published["files"][0]["id"]

    with pytest.raises(FakenodoError) as add_error:
        service.add_file(published["id"], "other.uvl", b"x")
    with pytest.raises(FakenodoError) as delete_error:
        service.delete_file(published["id"], file_id)

    assert add_error.value.status == delete_error.value.status == 400
    assert "newversion" in add_error.value.message


# ── the versioning rule: metadata → same DOI / files → new DOI ──────────────


def test_editing_metadata_of_a_published_deposition_keeps_its_doi(service):
    published = _published(service, title="Before")

    edited = service.update_metadata(published["id"], {"title": "After", "description": "more"})

    assert edited["metadata"] == {"title": "After", "description": "more"}
    assert edited["doi"] == published["doi"]
    assert edited["conceptdoi"] == published["conceptdoi"]
    assert edited["state"] == PUBLISHED
    # No new deposition appeared: an edit is not a version.
    assert len(service.list_depositions()) == 1


def test_changing_files_and_publishing_mints_a_new_doi_under_the_same_concept(service):
    first = _published(service)

    _, draft = service.new_version(first["id"])
    service.delete_file(draft["id"], draft["files"][0]["id"])
    service.add_file(draft["id"], "model.uvl", b"features\n    Root\n    Leaf\n")
    second = service.publish(draft["id"])

    assert second["doi"] != first["doi"]
    assert second["conceptdoi"] == first["conceptdoi"]
    assert second["conceptrecid"] == first["conceptrecid"]
    assert second["version"] == 2
    # The previous version is untouched and still resolves to its own DOI.
    assert service.get_deposition(first["id"])["doi"] == first["doi"]
    assert [v["id"] for v in service.list_versions(first["conceptrecid"])] == [first["id"], second["id"]]


def test_adding_a_file_also_counts_as_a_change(service):
    first = _published(service)

    _, draft = service.new_version(first["id"])
    service.add_file(draft["id"], "extra.uvl", b"features\n    Extra\n")
    second = service.publish(draft["id"])

    assert second["doi"] != first["doi"]
    assert second["conceptdoi"] == first["conceptdoi"]


def test_a_new_version_without_file_changes_cannot_be_published(service):
    first = _published(service)

    _, draft = service.new_version(first["id"])
    service.update_metadata(draft["id"], {"title": "Only the title changed"})

    with pytest.raises(FakenodoError) as error:
        service.publish(draft["id"])

    assert error.value.status == 400
    assert "files" in error.value.message
    assert service.get_deposition(draft["id"])["doi"] is None


def test_new_version_draft_copies_the_latest_version(service):
    first = _published(service, title="Original")

    original, draft = service.new_version(first["id"])

    assert original["id"] == first["id"]
    assert draft["state"] == DRAFT
    assert draft["doi"] is None
    assert draft["conceptdoi"] == first["conceptdoi"]
    assert draft["parent_id"] == first["id"]
    assert draft["metadata"] == {"title": "Original"}
    assert [f["filename"] for f in draft["files"]] == [f["filename"] for f in first["files"]]
    # The copies belong to the draft, not to the published version.
    assert {f["id"] for f in draft["files"]}.isdisjoint({f["id"] for f in first["files"]})


def test_new_version_returns_the_open_draft_instead_of_opening_another(service):
    first = _published(service)

    _, draft = service.new_version(first["id"])
    _, again = service.new_version(first["id"])

    assert again["id"] == draft["id"]


def test_new_version_of_a_draft_is_refused(service):
    deposition = service.create_deposition({})

    with pytest.raises(FakenodoError) as error:
        service.new_version(deposition["id"])
    assert error.value.status == 400


def test_new_version_of_an_older_version_builds_on_the_latest(service):
    first = _published(service)
    _, draft = service.new_version(first["id"])
    service.add_file(draft["id"], "second.uvl", b"two")
    second = service.publish(draft["id"])

    _, third_draft = service.new_version(first["id"])

    assert third_draft["parent_id"] == second["id"]
    assert third_draft["version"] == 3


# ── deleting ────────────────────────────────────────────────────────────────


def test_a_draft_can_be_deleted(service):
    deposition = service.create_deposition({})

    service.delete_deposition(deposition["id"])

    assert service.list_depositions() == []


def test_a_published_deposition_cannot_be_deleted(service):
    published = _published(service)

    with pytest.raises(FakenodoError) as error:
        service.delete_deposition(published["id"])
    assert error.value.status == 403


def test_unknown_depositions_are_404_everywhere(service):
    calls = [
        lambda: service.get_deposition(99),
        lambda: service.update_metadata(99, {}),
        lambda: service.add_file(99, "a", b""),
        lambda: service.publish(99),
        lambda: service.new_version(99),
        lambda: service.delete_deposition(99),
    ]
    for call in calls:
        with pytest.raises(FakenodoError) as error:
            call()
        assert error.value.status == 404
