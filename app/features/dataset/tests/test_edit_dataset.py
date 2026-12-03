"""Editing a published dataset, end to end, with Zenodo answered by fakenodo.

The edit page talks to the real ``ZenodoService``, configured as in
development (``ZENODO_API_URL`` at fakenodo, no token). Its HTTP calls are
answered by the same Flask test client, so the rule under test is fakenodo's
as well as ours: editing metadata keeps the DOI, changing files publishes a
new version with a new DOI under the same concept DOI.
"""

import hashlib
import io

import pytest

from app.features.auth.repositories import UserRepository
from app.features.dataset.models import BaseDataset, DOIMapping, PublicationType
from app.features.dataset.repositories import DataSetRepository, DSMetaDataRepository
from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService
from app.features.fakenodo.tests.conftest import RequestsThroughTestClient
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.models import HubfileViewRecord
from app.features.hubfile.repositories import HubfileRepository

pytestmark = pytest.mark.integration

FAKENODO_API = "http://localhost:5000/fakenodo/api/deposit/depositions"
MODEL = b"features\n    Car\n        mandatory\n            Engine\n"


@pytest.fixture
def zenodo(test_client, monkeypatch, tmp_path):
    """Point ZenodoService at a clean fakenodo served by ``test_client``, and uploads at ``tmp_path``."""
    from app.features.zenodo.services import ZenodoService

    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    monkeypatch.setenv("ZENODO_API_URL", FAKENODO_API)
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN", raising=False)
    test_client.application.extensions["fakenodo"] = FakenodoService(FakenodoRepository())
    # A client of its own, outside a ``with`` block: it keeps no request
    # context around, so calling it from inside another request or app
    # context (as the edit page does) pops its contexts in order.
    fakenodo = test_client.application.test_client()
    monkeypatch.setattr("app.features.zenodo.services.requests", RequestsThroughTestClient(fakenodo))
    service = ZenodoService()
    service.fakenodo = fakenodo
    return service


def _signup(test_client, email="owner@example.com"):
    response = test_client.post(
        "/signup/",
        data={"email": email, "password": "secret123", "name": "Olivia", "surname": "Owner"},
    )
    assert response.status_code in (302, 303)
    with test_client.application.app_context():
        return UserRepository().get_by_email(email).id


def _publish_dataset(test_client, zenodo, tmp_path, user_id, files=None):
    """A dataset with UVL files, published on fakenodo as upload_dataset does. Returns its id."""
    files = files or {"model.uvl": MODEL}
    with test_client.application.app_context():
        meta = DSMetaDataRepository().create(
            title="Grid 2026",
            description="Starting grid",
            publication_type=PublicationType.NONE,
            tags="f1",
        )
        dataset = DataSetRepository().create(user_id=user_id, ds_meta_data_id=meta.id)
        folder = tmp_path / "uploads" / f"user_{user_id}" / f"dataset_{dataset.id}"
        folder.mkdir(parents=True)

        deposition_id = zenodo.create_new_deposition(dataset)["id"]
        for name, content in files.items():
            (folder / name).write_bytes(content)
            fm_meta = FMMetaDataRepository().create(
                uvl_filename=name, title=name, description="", publication_type=PublicationType.NONE
            )
            feature_model = FeatureModelRepository().create(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)
            HubfileRepository().create(
                name=name,
                checksum=hashlib.md5(content).hexdigest(),
                size=len(content),
                data_set_id=dataset.id,
                feature_model_id=feature_model.id,
            )
            zenodo.upload_file_from_path(deposition_id, name, str(folder / name))
        published = zenodo.publish_deposition(deposition_id)
        DSMetaDataRepository().update(meta.id, deposition_id=deposition_id, dataset_doi=published["doi"])
        return dataset.id


def _dataset(dataset_id) -> BaseDataset:
    session = DataSetRepository().session
    session.expire_all()
    return session.get(BaseDataset, dataset_id)


def _form(**overrides):
    data = {
        "title": "Grid 2026",
        "desc": "Starting grid",
        "publication_type": "none",
        "publication_doi": "",
        "tags": "f1",
    }
    data.update(overrides)
    return data


def _edit(test_client, dataset_id, follow_redirects=False, **data):
    return test_client.post(
        f"/dataset/{dataset_id}/edit",
        data=_form(**data),
        content_type="multipart/form-data",
        follow_redirects=follow_redirects,
    )


def _deposition(zenodo, deposition_id):
    return zenodo.fakenodo.get(f"/fakenodo/api/deposit/depositions/{deposition_id}").get_json()


def _folder(tmp_path, user_id, dataset_id):
    return tmp_path / "uploads" / f"user_{user_id}" / f"dataset_{dataset_id}"


# ── access ───────────────────────────────────────────────────────────────────


def test_edit_page_redirects_anonymous_visitors_to_login(test_client):
    response = test_client.get("/dataset/1/edit", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_edit_page_shows_the_current_metadata_and_files_to_the_owner(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)

    response = test_client.get(f"/dataset/{dataset_id}/edit")

    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'value="Grid 2026"' in body
    assert "model.uvl" in body


def test_only_the_owner_can_edit_a_dataset(test_client, zenodo, tmp_path):
    owner_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, owner_id)
    test_client.get("/logout")
    _signup(test_client, email="intruder@example.com")

    assert test_client.get(f"/dataset/{dataset_id}/edit").status_code == 403
    assert _edit(test_client, dataset_id, title="Hijacked").status_code == 403
    with test_client.application.app_context():
        assert _dataset(dataset_id).ds_meta_data.title == "Grid 2026"


def test_a_dataset_that_is_not_on_zenodo_cannot_be_edited(test_client, zenodo):
    user_id = _signup(test_client)
    with test_client.application.app_context():
        meta = DSMetaDataRepository().create(
            title="Local only", description="Not synchronized", publication_type=PublicationType.NONE
        )
        dataset_id = DataSetRepository().create(user_id=user_id, ds_meta_data_id=meta.id).id

    assert test_client.get(f"/dataset/{dataset_id}/edit").status_code == 404


def test_the_owner_sees_the_edit_button_on_the_dataset_page(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        doi = _dataset(dataset_id).ds_meta_data.dataset_doi

    assert 'id="edit_dataset"' in test_client.get(f"/doi/{doi}/").get_data(as_text=True)
    test_client.get("/logout")
    assert 'id="edit_dataset"' not in test_client.get(f"/doi/{doi}/").get_data(as_text=True)


# ── metadata → same DOI ──────────────────────────────────────────────────────


def test_editing_only_metadata_keeps_the_doi(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        before = _dataset(dataset_id).ds_meta_data
        doi, deposition_id = before.dataset_doi, before.deposition_id

    response = _edit(test_client, dataset_id, title="Grid 2026 (final)", publication_type="report")

    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{doi}/")
    with test_client.application.app_context():
        meta = _dataset(dataset_id).ds_meta_data
        assert meta.title == "Grid 2026 (final)"
        assert meta.publication_type == PublicationType.REPORT
        assert (meta.dataset_doi, meta.deposition_id) == (doi, deposition_id)
        assert DOIMapping.query.count() == 0
    remote = _deposition(zenodo, deposition_id)
    assert remote["doi"] == doi
    assert remote["metadata"]["title"] == "Grid 2026 (final)"


def test_the_landing_page_confirms_the_edit(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)

    response = _edit(test_client, dataset_id, follow_redirects=True, title="Renamed")

    assert "The DOI does not change." in response.get_data(as_text=True)


def test_saving_without_changes_keeps_everything(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        doi = _dataset(dataset_id).ds_meta_data.dataset_doi

    response = _edit(test_client, dataset_id)

    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{doi}/")
    with test_client.application.app_context():
        assert _dataset(dataset_id).ds_meta_data.dataset_doi == doi


# ── files → new DOI, same concept DOI ────────────────────────────────────────


def test_adding_a_model_publishes_a_new_version_with_a_new_doi(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        before = _dataset(dataset_id).ds_meta_data
        old_doi, old_deposition_id = before.dataset_doi, before.deposition_id
    extra = b"features\n    Car\n        optional\n            DRS\n"

    response = _edit(test_client, dataset_id, title="Grid 2026 v2", new_files=[(io.BytesIO(extra), "extra.uvl")])

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        meta = dataset.ds_meta_data
        new_doi, new_deposition_id = meta.dataset_doi, meta.deposition_id
        assert new_doi != old_doi
        assert new_deposition_id != old_deposition_id
        assert meta.title == "Grid 2026 v2"
        assert sorted(f.name for f in dataset.files()) == ["extra.uvl", "model.uvl"]
        assert len(dataset.feature_models) == 2
        mapping = DOIMapping.query.one()
        assert (mapping.dataset_doi_old, mapping.dataset_doi_new) == (old_doi, new_doi)
    assert response.headers["Location"].endswith(f"/doi/{new_doi}/")

    old_version = _deposition(zenodo, old_deposition_id)
    new_version = _deposition(zenodo, new_deposition_id)
    assert new_version["conceptdoi"] == old_version["conceptdoi"]
    assert new_version["metadata"]["title"] == "Grid 2026 v2"
    assert sorted(f["filename"] for f in new_version["files"]) == ["extra.uvl", "model.uvl"]
    assert old_version["doi"] == old_doi  # the previous version is still there

    assert (_folder(tmp_path, user_id, dataset_id) / "extra.uvl").read_bytes() == extra
    # Old links lead to the dataset's current version.
    redirect = test_client.get(f"/doi/{old_doi}/", follow_redirects=False)
    assert redirect.headers["Location"].endswith(f"/doi/{new_doi}/")


def test_removing_a_model_publishes_a_new_version_without_it(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    files = {"a.uvl": MODEL, "b.uvl": MODEL + b"            Gearbox\n"}
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id, files=files)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        old_doi = dataset.ds_meta_data.dataset_doi
        b_id = next(f.id for f in dataset.files() if f.name == "b.uvl")
        session = DataSetRepository().session
        session.add(HubfileViewRecord(file_id=b_id, view_cookie="cookie"))
        session.commit()

    response = _edit(test_client, dataset_id, remove_files=[str(b_id)])

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        assert [f.name for f in dataset.files()] == ["a.uvl"]
        assert len(dataset.feature_models) == 1
        assert dataset.ds_meta_data.dataset_doi != old_doi
        assert HubfileViewRecord.query.count() == 0
        deposition_id = dataset.ds_meta_data.deposition_id
    assert [f["filename"] for f in _deposition(zenodo, deposition_id)["files"]] == ["a.uvl"]
    assert not (_folder(tmp_path, user_id, dataset_id) / "b.uvl").exists()


def test_replacing_a_model_with_new_content_publishes_a_new_version(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        old_doi, file_id = dataset.ds_meta_data.dataset_doi, dataset.files()[0].id
    changed = MODEL + b"            Turbo\n"

    response = _edit(
        test_client, dataset_id, remove_files=[str(file_id)], new_files=[(io.BytesIO(changed), "model.uvl")]
    )

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        assert dataset.ds_meta_data.dataset_doi != old_doi
        [hubfile] = dataset.files()
        assert (hubfile.name, hubfile.checksum) == ("model.uvl", hashlib.md5(changed).hexdigest())
    assert (_folder(tmp_path, user_id, dataset_id) / "model.uvl").read_bytes() == changed


def test_replacing_a_model_with_the_same_content_is_not_a_new_version(test_client, zenodo, tmp_path):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        old_doi, file_id = dataset.ds_meta_data.dataset_doi, dataset.files()[0].id

    response = _edit(test_client, dataset_id, remove_files=[str(file_id)], new_files=[(io.BytesIO(MODEL), "model.uvl")])

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        assert dataset.ds_meta_data.dataset_doi == old_doi
        assert [f.id for f in dataset.files()] == [file_id]


# ── rejected edits change nothing ────────────────────────────────────────────


@pytest.mark.parametrize("case", ["remove every file", "not a uvl", "name already taken"])
def test_invalid_file_changes_are_rejected_and_nothing_changes(test_client, zenodo, tmp_path, case):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        doi, file_id = dataset.ds_meta_data.dataset_doi, dataset.files()[0].id

    data = {
        "remove every file": {"remove_files": [str(file_id)]},
        "not a uvl": {"new_files": [(io.BytesIO(b"x"), "notes.txt")]},
        "name already taken": {"new_files": [(io.BytesIO(MODEL + b" "), "model.uvl")]},
    }[case]
    response = _edit(test_client, dataset_id, title="Should not stick", **data)

    assert response.status_code == 400
    assert 'id="edit_error"' in response.get_data(as_text=True)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        assert dataset.ds_meta_data.title == "Grid 2026"
        assert dataset.ds_meta_data.dataset_doi == doi
        assert [f.id for f in dataset.files()] == [file_id]


def test_when_zenodo_fails_nothing_changes_locally(test_client, zenodo, tmp_path, monkeypatch):
    user_id = _signup(test_client)
    dataset_id = _publish_dataset(test_client, zenodo, tmp_path, user_id)
    with test_client.application.app_context():
        doi = _dataset(dataset_id).ds_meta_data.dataset_doi

    def zenodo_down(*args, **kwargs):
        raise Exception("Zenodo is down")

    monkeypatch.setattr("app.features.zenodo.services.ZenodoService.publish_new_version_from_paths", zenodo_down)
    response = _edit(test_client, dataset_id, title="Lost edit", new_files=[(io.BytesIO(MODEL + b" "), "new.uvl")])

    assert response.status_code == 502
    assert "Zenodo is down" in response.get_data(as_text=True)
    with test_client.application.app_context():
        dataset = _dataset(dataset_id)
        assert dataset.ds_meta_data.title == "Grid 2026"
        assert dataset.ds_meta_data.dataset_doi == doi
        assert [f.name for f in dataset.files()] == ["model.uvl"]
    assert not (_folder(tmp_path, user_id, dataset_id) / "new.uvl").exists()
