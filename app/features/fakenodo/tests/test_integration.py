"""HTTP integration tests for fakenodo.

The first part drives the Zenodo-shaped API through the Flask test client and
checks status codes and payloads. The second part runs the real
``ZenodoService`` against fakenodo, configured as in development (only
``ZENODO_API_URL`` changed, no ``ZENODO_ACCESS_TOKEN``), which is the
acceptance criterion of the WI: uvlhub's Zenodo integration works on fakenodo
with no token.
"""

import io
from types import SimpleNamespace

import pytest

from app.features.dataset.models import PublicationType

pytestmark = pytest.mark.integration

API = "/fakenodo/api/deposit/depositions"


def _create(client, metadata=None):
    response = client.post(API, json={"metadata": metadata or {"title": "Dataset"}})
    assert response.status_code == 201
    return response.get_json()


def _upload(client, deposition_id, name="model.uvl", content=b"features\n    Root\n"):
    return client.post(
        f"{API}/{deposition_id}/files",
        data={"name": name, "file": (io.BytesIO(content), name)},
        content_type="multipart/form-data",
    )


def _published(client, **kwargs):
    deposition = _create(client, **kwargs)
    assert _upload(client, deposition["id"]).status_code == 201
    response = client.post(f"{API}/{deposition['id']}/actions/publish")
    assert response.status_code == 202
    return response.get_json()


# ── the Zenodo-shaped API ───────────────────────────────────────────────────


def test_create_answers_201_with_a_zenodo_like_draft(fakenodo_client):
    response = fakenodo_client.post(API, json={"metadata": {"title": "My dataset"}})

    assert response.status_code == 201
    body = response.get_json()
    assert body["id"] == 2
    assert body["conceptrecid"] == "1"  # Zenodo sends it as a string
    assert body["doi"] == ""
    assert body["state"] == "unsubmitted"
    assert body["submitted"] is False
    assert body["metadata"]["title"] == "My dataset"
    assert body["metadata"]["prereserve_doi"] == {"doi": "10.5281/fakenodo.2", "recid": 2}
    assert body["links"]["self"].endswith(f"{API}/2")
    assert body["links"]["html"].endswith("/fakenodo/records/2")


def test_create_with_an_empty_body_is_allowed(fakenodo_client):
    assert fakenodo_client.post(API).status_code == 201


def test_create_rejects_a_body_that_is_not_an_object(fakenodo_client):
    response = fakenodo_client.post(API, data="[1, 2]", content_type="application/json")

    assert response.status_code == 400
    assert response.get_json()["status"] == 400


def test_get_and_list_return_the_depositions(fakenodo_client):
    first = _create(fakenodo_client, {"title": "One"})
    second = _create(fakenodo_client, {"title": "Two"})

    assert fakenodo_client.get(f"{API}/{first['id']}").get_json()["title"] == "One"
    listed = fakenodo_client.get(API)
    assert listed.status_code == 200
    assert [d["id"] for d in listed.get_json()] == [first["id"], second["id"]]


def test_unknown_deposition_is_a_json_404(fakenodo_client):
    response = fakenodo_client.get(f"{API}/999")

    assert response.status_code == 404
    assert response.get_json() == {"status": 404, "message": "Deposition 999 not found"}


def test_upload_answers_201_with_the_file(fakenodo_client):
    deposition = _create(fakenodo_client)

    response = _upload(fakenodo_client, deposition["id"], content=b"abc")

    assert response.status_code == 201
    body = response.get_json()
    assert body["filename"] == "model.uvl"
    assert body["filesize"] == 3
    assert body["checksum"] == "900150983cd24fb0d6963f7d28e17f72"  # md5("abc")
    files = fakenodo_client.get(f"{API}/{deposition['id']}/files").get_json()
    assert [f["filename"] for f in files] == ["model.uvl"]


def test_upload_without_a_file_is_400(fakenodo_client):
    deposition = _create(fakenodo_client)

    response = fakenodo_client.post(f"{API}/{deposition['id']}/files", data={"name": "x"})

    assert response.status_code == 400


def test_publish_answers_202_with_the_doi(fakenodo_client):
    published = _published(fakenodo_client)

    assert published["state"] == "done"
    assert published["submitted"] is True
    assert published["doi"] == f"10.5281/fakenodo.{published['id']}"
    assert published["conceptdoi"] == f"10.5281/fakenodo.{published['conceptrecid']}"
    assert published["doi_url"] == f"https://doi.org/{published['doi']}"


def test_publish_without_files_is_400(fakenodo_client):
    deposition = _create(fakenodo_client)

    assert fakenodo_client.post(f"{API}/{deposition['id']}/actions/publish").status_code == 400


def test_delete_answers_204_for_a_draft_and_403_once_published(fakenodo_client):
    draft = _create(fakenodo_client)
    published = _published(fakenodo_client)

    assert fakenodo_client.delete(f"{API}/{draft['id']}").status_code == 204
    assert fakenodo_client.get(f"{API}/{draft['id']}").status_code == 404
    assert fakenodo_client.delete(f"{API}/{published['id']}").status_code == 403


def test_put_metadata_keeps_the_doi(fakenodo_client):
    published = _published(fakenodo_client, metadata={"title": "Before"})

    response = fakenodo_client.put(f"{API}/{published['id']}", json={"metadata": {"title": "After"}})

    assert response.status_code == 200
    assert response.get_json()["title"] == "After"
    assert response.get_json()["doi"] == published["doi"]


def test_put_without_metadata_is_400(fakenodo_client):
    deposition = _create(fakenodo_client)

    assert fakenodo_client.put(f"{API}/{deposition['id']}", json={"title": "x"}).status_code == 400


def test_newversion_answers_201_pointing_at_the_new_draft(fakenodo_client):
    published = _published(fakenodo_client)

    response = fakenodo_client.post(f"{API}/{published['id']}/actions/newversion")

    assert response.status_code == 201
    body = response.get_json()
    # As in Zenodo: the original deposition, with the draft in links.latest_draft.
    assert body["id"] == published["id"]
    draft_url = body["links"]["latest_draft"]
    draft = fakenodo_client.get(draft_url.split("localhost", 1)[-1]).get_json()
    assert draft["state"] == "unsubmitted"
    assert draft["conceptrecid"] == published["conceptrecid"]


def test_files_then_publish_mints_a_new_doi_over_http(fakenodo_client):
    first = _published(fakenodo_client)
    draft_url = fakenodo_client.post(f"{API}/{first['id']}/actions/newversion").get_json()["links"]["latest_draft"]
    draft_id = int(draft_url.rsplit("/", 1)[-1])
    draft = fakenodo_client.get(f"{API}/{draft_id}").get_json()

    assert fakenodo_client.delete(f"{API}/{draft_id}/files/{draft['files'][0]['id']}").status_code == 204
    assert _upload(fakenodo_client, draft_id, content=b"features\n    Changed\n").status_code == 201
    second = fakenodo_client.post(f"{API}/{draft_id}/actions/publish")

    assert second.status_code == 202
    assert second.get_json()["doi"] != first["doi"]
    assert second.get_json()["conceptdoi"] == first["conceptdoi"]


def test_publishing_a_new_version_without_file_changes_is_400(fakenodo_client):
    first = _published(fakenodo_client)
    draft_url = fakenodo_client.post(f"{API}/{first['id']}/actions/newversion").get_json()["links"]["latest_draft"]
    draft_id = int(draft_url.rsplit("/", 1)[-1])

    response = fakenodo_client.post(f"{API}/{draft_id}/actions/publish")

    assert response.status_code == 400
    assert "files" in response.get_json()["message"]


def test_access_token_is_accepted_but_not_required(fakenodo_client):
    assert fakenodo_client.get(API).status_code == 200
    assert fakenodo_client.get(API, query_string={"access_token": "anything"}).status_code == 200


# ── web pages ───────────────────────────────────────────────────────────────


def test_index_lists_the_depositions(fakenodo_client):
    _published(fakenodo_client, metadata={"title": "Listed dataset"})

    response = fakenodo_client.get("/fakenodo")

    assert response.status_code == 200
    assert b"Listed dataset" in response.data


def test_record_page_shows_the_doi_and_its_versions(fakenodo_client):
    published = _published(fakenodo_client, metadata={"title": "Recorded dataset"})

    response = fakenodo_client.get(f"/fakenodo/records/{published['id']}")

    assert response.status_code == 200
    assert b"Recorded dataset" in response.data
    assert published["doi"].encode() in response.data
    assert b"Version 1" in response.data


def test_record_page_of_an_unknown_record_is_404(fakenodo_client):
    assert fakenodo_client.get("/fakenodo/records/999").status_code == 404


# ── uvlhub's ZenodoService against fakenodo, without a token ────────────────


def _dataset_stub(dataset_id=1, title="F1 dataset"):
    meta = SimpleNamespace(
        title=title,
        description="A dataset",
        publication_type=PublicationType.NONE,
        tags="f1, test",
        authors=[SimpleNamespace(name="Doe, Jane", affiliation="US", orcid=None)],
    )
    return SimpleNamespace(id=dataset_id, ds_meta_data=meta)


def _feature_model(tmp_path, user, dataset, filename, content):
    folder = tmp_path / f"user_{user.id}" / f"dataset_{dataset.id}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(content)
    return SimpleNamespace(fm_meta_data=SimpleNamespace(uvl_filename=filename))


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr("app.features.zenodo.services.uploads_folder_name", lambda: str(tmp_path))
    return tmp_path


def test_dataset_upload_flow_works_against_fakenodo_without_a_token(zenodo_against_fakenodo, uploads):
    """The calls DataSetService.upload_dataset makes, in the same order."""
    zenodo = zenodo_against_fakenodo
    user, dataset = SimpleNamespace(id=1), _dataset_stub()
    feature_model = _feature_model(uploads, user, dataset, "model.uvl", b"features\n    Root\n")

    created = zenodo.create_new_deposition(dataset)
    assert created["conceptrecid"]  # what upload_dataset checks before going on
    deposition_id = created["id"]
    zenodo.upload_file(dataset, deposition_id, feature_model, user=user)
    zenodo.publish_deposition(deposition_id)
    doi = zenodo.get_doi(deposition_id)

    assert doi == f"10.5281/fakenodo.{deposition_id}"
    # No token was configured, so none was sent.
    assert all("access_token" not in params for _, _, params in zenodo.transport.calls)
    assert all(url.startswith("http://localhost:5000/fakenodo/api/") for _, url, _ in zenodo.transport.calls)


def test_zenodo_metadata_reaches_fakenodo(zenodo_against_fakenodo, fakenodo_client):
    created = zenodo_against_fakenodo.create_new_deposition(_dataset_stub(title="Monaco 2026"))

    stored = fakenodo_client.get(f"{API}/{created['id']}").get_json()["metadata"]
    assert stored["title"] == "Monaco 2026"
    assert stored["creators"] == [{"name": "Doe, Jane", "affiliation": "US"}]
    assert stored["keywords"] == ["f1", "test", "uvlhub"]


def test_zenodo_metadata_edit_keeps_the_doi_and_new_files_get_a_new_doi(zenodo_against_fakenodo, uploads):
    zenodo = zenodo_against_fakenodo
    user, dataset = SimpleNamespace(id=1), _dataset_stub()
    original = _feature_model(uploads, user, dataset, "model.uvl", b"features\n    Root\n")
    deposition_id = zenodo.create_new_deposition(dataset)["id"]
    zenodo.upload_file(dataset, deposition_id, original, user=user)
    first = zenodo.publish_deposition(deposition_id)

    edited = zenodo.update_metadata(deposition_id, _dataset_stub(title="Renamed"))
    assert edited["doi"] == first["doi"]
    assert edited["title"] == "Renamed"

    changed = _feature_model(uploads, user, dataset, "model.uvl", b"features\n    Root\n    Leaf\n")
    second = zenodo.publish_new_version(dataset, deposition_id, [changed], user=user)

    assert second["doi"] != first["doi"]
    assert second["conceptdoi"] == first["conceptdoi"]
    assert [f["filename"] for f in second["files"]] == ["model.uvl"]
    assert zenodo.get_doi(deposition_id) == first["doi"]


def test_zenodo_new_version_with_the_same_files_is_refused(zenodo_against_fakenodo, uploads):
    zenodo = zenodo_against_fakenodo
    user, dataset = SimpleNamespace(id=1), _dataset_stub()
    feature_model = _feature_model(uploads, user, dataset, "model.uvl", b"features\n    Root\n")
    deposition_id = zenodo.create_new_deposition(dataset)["id"]
    zenodo.upload_file(dataset, deposition_id, feature_model, user=user)
    zenodo.publish_deposition(deposition_id)

    with pytest.raises(Exception, match="Failed to publish deposition"):
        zenodo.publish_new_version(dataset, deposition_id, [feature_model], user=user)


def test_zenodo_connection_check_succeeds_against_fakenodo(
    zenodo_against_fakenodo, fakenodo_app, tmp_path, monkeypatch
):
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))

    with fakenodo_app.app_context():
        result = zenodo_against_fakenodo.test_full_connection().get_json()

    assert result == {"success": True, "messages": []}
    assert zenodo_against_fakenodo.test_connection() is True
