"""Building a dataset of one's own from files of published datasets.

The user ticks files on the pages of published datasets, which adds them to a
selection kept in the session, and builds a new dataset from it on the
selection page. The new dataset is created and published on fakenodo as an
upload is, and each of its files keeps its provenance: the dataset and DOI it
was taken from, shown on the new dataset's page.
"""

import hashlib
import io
import os

import pytest

from app.features.dataset.models import BaseDataset, FileProvenance, PublicationType, UVLDataset
from app.features.dataset.repositories import DSMetaDataRepository, UVLDatasetRepository
from app.features.dataset.services import DataSetService
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.tests.conftest import FAKENODO_API, data_file, signup, stage
from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService
from app.features.fakenodo.tests.conftest import RequestsThroughTestClient
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.models import Hubfile
from app.features.hubfile.repositories import HubfileRepository

pytestmark = pytest.mark.integration

ITALIA = "gp_italia_2024.csv"
SINGAPUR = "gp_singapur_2024.csv"
MODEL = b"features\n    Car\n        mandatory\n            Engine\n"


def _metadata(**overrides):
    data = {"title": "Mi selección", "desc": "Archivos de varios datasets", "publication_type": "none", "tags": ""}
    data.update(overrides)
    return data


def _upload_f1(test_client, name, title) -> dict:
    """Upload and publish an F1 dataset with one CSV as the logged-in user. Returns its id, DOI and file id."""
    stage(test_client, name, data_file(name))
    response = test_client.post(
        "/f1_dataset/upload",
        data={**_metadata(title=title, desc=title), "csv_files-0": name},
    )
    assert response.status_code == 200
    with test_client.application.app_context():
        meta = DSMetaDataRepository().model.query.filter_by(title=title).one()
        dataset = meta.data_set
        return {"id": dataset.id, "doi": meta.dataset_doi, "file": dataset.files()[0].id}


def _publish_uvl(test_client, user_id, title, files) -> dict:
    """A UVL dataset with ``files``, published on fakenodo as an upload is. Returns its id, DOI and file ids."""
    from app.features.zenodo.services import ZenodoService

    with test_client.application.app_context():
        meta = DSMetaDataRepository().create(title=title, description=title, publication_type=PublicationType.NONE)
        dataset = UVLDatasetRepository().create(user_id=user_id, ds_meta_data_id=meta.id)
        folder = DataSetService.dataset_folder(dataset)
        os.makedirs(folder)
        zenodo = ZenodoService()
        deposition_id = zenodo.create_new_deposition(dataset)["id"]
        file_ids = []
        for name, content in files.items():
            path = os.path.join(folder, name)
            with open(path, "wb") as handle:
                handle.write(content)
            fm_meta = FMMetaDataRepository().create(
                uvl_filename=name, title=name, description="", publication_type=PublicationType.NONE
            )
            feature_model = FeatureModelRepository().create(data_set_id=dataset.id, fm_meta_data_id=fm_meta.id)
            hubfile = HubfileRepository().create(
                name=name,
                checksum=hashlib.md5(content).hexdigest(),
                size=len(content),
                data_set_id=dataset.id,
                feature_model_id=feature_model.id,
            )
            file_ids.append(hubfile.id)
            zenodo.upload_file_from_path(deposition_id, name, path)
        published = zenodo.publish_deposition(deposition_id)
        DSMetaDataRepository().update(meta.id, deposition_id=deposition_id, dataset_doi=published["doi"])
        return {"id": dataset.id, "doi": published["doi"], "files": file_ids}


def _select(test_client, *file_ids, next_url="/"):
    return test_client.post("/dataset/selection/add", data={"file_ids": list(file_ids), "next": next_url})


def _build(test_client, **metadata):
    return test_client.post("/dataset/selection", data=_metadata(**metadata))


def _dataset_titled(title) -> BaseDataset:
    session = DSMetaDataRepository().session
    session.expire_all()
    return DSMetaDataRepository().model.query.filter_by(title=title).one().data_set


@pytest.fixture
def uploads(monkeypatch, tmp_path):
    """Keep uploads under ``tmp_path``: temp folders use UPLOADS_DIR and dataset folders WORKING_DIR/uploads."""
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))


@pytest.fixture
def fakenodo(test_client, monkeypatch):
    """Point ZenodoService at a clean fakenodo served by ``test_client``."""
    monkeypatch.setenv("ZENODO_API_URL", FAKENODO_API)
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN", raising=False)
    test_client.application.extensions["fakenodo"] = FakenodoService(FakenodoRepository())
    client = test_client.application.test_client()
    monkeypatch.setattr("app.features.zenodo.services.requests", RequestsThroughTestClient(client))


@pytest.fixture
def f1_sources(test_client, uploads, fakenodo):
    """Two published F1 datasets, one race each, uploaded by another user, and the builder logged in."""
    signup(test_client, "author@example.com")
    italia = _upload_f1(test_client, ITALIA, "Monza 2024")
    singapur = _upload_f1(test_client, SINGAPUR, "Singapur 2024")
    test_client.get("/logout")
    signup(test_client, "builder@example.com")
    return {"italia": italia, "singapur": singapur}


# ── the selection ────────────────────────────────────────────────────────────


def test_selection_page_asks_anonymous_visitors_to_log_in(test_client):
    response = test_client.get("/dataset/selection")

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_an_empty_selection_explains_how_to_fill_it(test_client):
    signup(test_client)

    body = test_client.get("/dataset/selection").get_data(as_text=True)

    assert 'id="empty_selection"' in body
    assert "build_dataset_form" not in body


def test_published_dataset_page_lets_a_logged_in_user_pick_its_files(test_client, f1_sources):
    body = test_client.get(f"/doi/{f1_sources['italia']['doi']}/").get_data(as_text=True)

    assert 'id="select_files"' in body
    assert f'id="select_file_{f1_sources["italia"]["file"]}"' in body


def test_added_files_are_listed_with_the_dataset_they_come_from(test_client, f1_sources):
    italia, singapur = f1_sources["italia"], f1_sources["singapur"]

    response = _select(test_client, italia["file"], next_url=f"/doi/{italia['doi']}/")
    _select(test_client, singapur["file"])

    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{italia['doi']}/")
    body = test_client.get("/dataset/selection").get_data(as_text=True)
    assert ITALIA in body and SINGAPUR in body
    assert "Monza 2024" in body and "Singapur 2024" in body
    assert 'id="selection_count">2<' in body


def test_adding_a_file_twice_keeps_it_once(test_client, f1_sources):
    file_id = f1_sources["italia"]["file"]

    _select(test_client, file_id)
    _select(test_client, file_id)

    body = test_client.get("/dataset/selection").get_data(as_text=True)
    assert 'id="selection_count">1<' in body


def test_next_must_be_a_path_of_the_site(test_client, f1_sources):
    response = _select(test_client, f1_sources["italia"]["file"], next_url="https://evil.example.com/")

    assert response.headers["Location"].endswith("/dataset/selection")


def test_unknown_files_are_not_added(test_client, f1_sources):
    _select(test_client, 999999)

    body = test_client.get("/dataset/selection").get_data(as_text=True)
    assert "Choose files that exist." in body
    assert 'id="empty_selection"' in body


def test_files_of_an_unpublished_dataset_are_not_added(test_client, f1_sources):
    with test_client.application.app_context():
        file_id = f1_sources["italia"]["file"]
        dataset = DSMetaDataRepository().session.get(Hubfile, file_id).data_set
        DSMetaDataRepository().update(dataset.ds_meta_data_id, dataset_doi=None)

    _select(test_client, file_id)

    body = test_client.get("/dataset/selection").get_data(as_text=True)
    assert "Only files of published datasets can be selected." in body


def test_files_of_another_type_are_not_added(test_client, f1_sources):
    with test_client.application.app_context():
        user_id = DSMetaDataRepository().session.get(Hubfile, f1_sources["italia"]["file"]).data_set.user_id
    uvl = _publish_uvl(test_client, user_id, "Coches", {"car.uvl": MODEL})
    _select(test_client, f1_sources["italia"]["file"])

    _select(test_client, uvl["files"][0])

    body = test_client.get("/dataset/selection").get_data(as_text=True)
    assert "A dataset holds files of one type only." in body
    assert 'id="selection_count">1<' in body


def test_a_file_can_be_removed_and_the_selection_emptied(test_client, f1_sources):
    italia, singapur = f1_sources["italia"]["file"], f1_sources["singapur"]["file"]
    _select(test_client, italia, singapur)

    test_client.post(f"/dataset/selection/remove/{italia}")
    assert 'id="selection_count">1<' in test_client.get("/dataset/selection").get_data(as_text=True)

    test_client.post("/dataset/selection/clear")
    assert 'id="empty_selection"' in test_client.get("/dataset/selection").get_data(as_text=True)


def test_the_selection_belongs_to_the_user_who_made_it(test_client, f1_sources):
    _select(test_client, f1_sources["italia"]["file"])
    test_client.get("/logout")
    signup(test_client, "other@example.com")

    body = test_client.get("/dataset/selection").get_data(as_text=True)

    assert 'id="empty_selection"' in body


# ── building the dataset ─────────────────────────────────────────────────────


def test_an_f1_dataset_is_built_published_and_keeps_the_provenance_of_its_files(test_client, f1_sources):
    italia, singapur = f1_sources["italia"], f1_sources["singapur"]
    _select(test_client, italia["file"], singapur["file"])

    response = _build(test_client)

    with test_client.application.app_context():
        dataset = _dataset_titled("Mi selección")
        assert isinstance(dataset, F1Dataset)
        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/doi/{dataset.ds_meta_data.dataset_doi}/")
        assert dataset.ds_meta_data.dataset_doi not in (italia["doi"], singapur["doi"])
        assert dataset.grand_prix_count == 2
        assert dataset.countries == ["Italia", "Singapur"]
        assert [author.name for author in dataset.ds_meta_data.authors] == ["Alonso, Fernando"]

        provenance = {p.file.name: p for p in dataset.get_provenance()}
        assert provenance[ITALIA].source_file_id == italia["file"]
        assert provenance[ITALIA].source_dataset_id == italia["id"]
        assert provenance[ITALIA].source_dataset_title == "Monza 2024"
        assert provenance[ITALIA].source_dataset_doi == italia["doi"]
        assert provenance[SINGAPUR].source_dataset_doi == singapur["doi"]

        folder = DataSetService.dataset_folder(dataset)
        for hubfile in dataset.files():
            with open(f"{folder}/{hubfile.name}", "rb") as handle:
                assert hashlib.md5(handle.read()).hexdigest() == hubfile.checksum
        # The sources keep their files.
        assert len(_dataset_titled("Monza 2024").files()) == 1

    assert 'id="empty_selection"' in test_client.get("/dataset/selection").get_data(as_text=True)


def test_the_new_dataset_page_links_each_file_to_its_source(test_client, f1_sources):
    italia, singapur = f1_sources["italia"], f1_sources["singapur"]
    _select(test_client, italia["file"], singapur["file"])

    page = test_client.get(_build(test_client).headers["Location"]).get_data(as_text=True)

    assert 'id="provenance"' in page
    for source, title in ((italia, "Monza 2024"), (singapur, "Singapur 2024")):
        assert f'href="/doi/{source["doi"]}/"' in page
        assert title in page
        assert test_client.get(f"/doi/{source['doi']}/").status_code == 200


def test_a_dataset_uploaded_as_usual_shows_no_provenance(test_client, f1_sources):
    page = test_client.get(f"/doi/{f1_sources['italia']['doi']}/").get_data(as_text=True)

    assert 'id="provenance"' not in page


def test_a_uvl_dataset_is_built_with_a_feature_model_per_file_and_renames_repeated_names(test_client, f1_sources):
    with test_client.application.app_context():
        user_id = DSMetaDataRepository().session.get(Hubfile, f1_sources["italia"]["file"]).data_set.user_id
    first = _publish_uvl(test_client, user_id, "Coches", {"model.uvl": MODEL})
    second = _publish_uvl(test_client, user_id, "Motos", {"model.uvl": MODEL + b"            Wheel\n"})
    _select(test_client, first["files"][0], second["files"][0])

    assert _build(test_client, title="Vehículos").status_code == 302

    with test_client.application.app_context():
        dataset = _dataset_titled("Vehículos")
        assert isinstance(dataset, UVLDataset)
        assert dataset.ds_meta_data.dataset_doi
        assert sorted(hubfile.name for hubfile in dataset.files()) == ["model (1).uvl", "model.uvl"]
        assert len(dataset.feature_models) == 2
        provenance = {p.file.name: p for p in dataset.get_provenance()}
        assert provenance["model (1).uvl"].source_file_name == "model.uvl"
        assert provenance["model (1).uvl"].source_dataset_doi == second["doi"]
        assert provenance["model.uvl"].source_dataset_doi == first["doi"]


def test_a_race_taken_twice_is_rejected_and_nothing_is_created(test_client, f1_sources):
    test_client.get("/logout")
    signup(test_client, "author2@example.com")
    copy = _upload_f1(test_client, ITALIA, "Monza otra vez")
    _select(test_client, f1_sources["italia"]["file"], copy["file"])

    response = _build(test_client)

    assert response.status_code == 400
    assert "ya está en" in response.get_data(as_text=True)
    with test_client.application.app_context():
        assert BaseDataset.query.count() == 3
        assert FileProvenance.query.count() == 0
    assert 'id="selection_count">2<' in test_client.get("/dataset/selection").get_data(as_text=True)


def test_the_metadata_is_required(test_client, f1_sources):
    _select(test_client, f1_sources["italia"]["file"])

    response = _build(test_client, title="")

    assert response.status_code == 400
    with test_client.application.app_context():
        assert BaseDataset.query.count() == 2


def test_an_empty_selection_cannot_be_built(test_client, f1_sources):
    response = _build(test_client)

    assert response.status_code == 400
    assert "Your selection is empty." in response.get_data(as_text=True)


def test_provenance_outlives_a_new_version_of_the_source(test_client, f1_sources):
    italia = f1_sources["italia"]
    _select(test_client, italia["file"])
    _build(test_client)

    # The author of the source publishes a new version of it, with another race.
    test_client.get("/logout")
    test_client.post("/login", data={"email": "author@example.com", "password": "secret123"})
    edit = test_client.post(
        f"/dataset/{italia['id']}/edit",
        data={
            **_metadata(title="Monza 2024", publication_doi=""),
            "new_files": (io.BytesIO(data_file(SINGAPUR)), SINGAPUR),
        },
        content_type="multipart/form-data",
    )
    assert edit.status_code == 302

    with test_client.application.app_context():
        provenance = _dataset_titled("Mi selección").get_provenance()[0]
        assert provenance.source_dataset_doi == italia["doi"]
        new_doi = _dataset_titled("Monza 2024").ds_meta_data.dataset_doi
    assert new_doi != italia["doi"]
    # The old DOI of the provenance leads to the current version of the source.
    response = test_client.get(f"/doi/{italia['doi']}/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{new_doi}/")


def test_removing_a_file_of_the_built_dataset_drops_its_provenance(test_client, f1_sources):
    _select(test_client, f1_sources["italia"]["file"], f1_sources["singapur"]["file"])
    _build(test_client)
    with test_client.application.app_context():
        built = _dataset_titled("Mi selección")
        built_id = built.id
        removed = next(hubfile.id for hubfile in built.files() if hubfile.name == SINGAPUR)

    edit = test_client.post(
        f"/dataset/{built_id}/edit",
        data={**_metadata(publication_doi=""), "remove_files": [removed]},
        content_type="multipart/form-data",
    )

    assert edit.status_code == 302
    with test_client.application.app_context():
        assert [p.file.name for p in _dataset_titled("Mi selección").get_provenance()] == [ITALIA]
        assert FileProvenance.query.count() == 1


def test_provenance_outlives_the_removal_of_the_source_file(test_client, f1_sources):
    italia = f1_sources["italia"]
    _select(test_client, italia["file"])
    _build(test_client)

    # The author of the source replaces its only file.
    test_client.get("/logout")
    test_client.post("/login", data={"email": "author@example.com", "password": "secret123"})
    edit = test_client.post(
        f"/dataset/{italia['id']}/edit",
        data={
            **_metadata(title="Monza 2024", publication_doi=""),
            "remove_files": [italia["file"]],
            "new_files": (io.BytesIO(data_file(SINGAPUR)), SINGAPUR),
        },
        content_type="multipart/form-data",
    )
    assert edit.status_code == 302

    with test_client.application.app_context():
        provenance = _dataset_titled("Mi selección").get_provenance()[0]
        assert provenance.source_file_id is None
        assert provenance.source_file_name == ITALIA
        assert provenance.source_dataset_id == italia["id"]
        assert provenance.source_dataset_doi == italia["doi"]


# ── naming ───────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_repeated_file_names_get_a_number():
    files = [Hubfile(name="a.csv"), Hubfile(name="b.csv"), Hubfile(name="a.csv"), Hubfile(name="a.csv")]

    assert DataSetService._unique_names(files) == ["a.csv", "b.csv", "a (1).csv", "a (2).csv"]
