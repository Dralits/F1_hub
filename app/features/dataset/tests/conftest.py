"""Fixtures and helpers shared by the cart tests and the tests of building a dataset from the cart."""

import hashlib
import os

import pytest

from app.features.dataset.models import BaseDataset, PublicationType
from app.features.dataset.repositories import DSMetaDataRepository, UVLDatasetRepository
from app.features.dataset.services import DataSetService
from app.features.f1_dataset.tests.conftest import FAKENODO_API, data_file, signup, stage
from app.features.fakenodo.repositories import FakenodoRepository
from app.features.fakenodo.services import FakenodoService
from app.features.fakenodo.tests.conftest import RequestsThroughTestClient
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.repositories import HubfileRepository

ITALIA = "gp_italia_2024.csv"
SINGAPUR = "gp_singapur_2024.csv"
MODEL = b"features\n    Car\n        mandatory\n            Engine\n"


def metadata(**overrides):
    data = {"title": "Mi selección", "desc": "Archivos de varios datasets", "publication_type": "none", "tags": ""}
    data.update(overrides)
    return data


def upload_f1(test_client, name, title) -> dict:
    """Upload and publish an F1 dataset with one CSV as the logged-in user. Returns its id, DOI and file id."""
    stage(test_client, name, data_file(name))
    response = test_client.post(
        "/f1_dataset/upload",
        data={**metadata(title=title, desc=title), "csv_files-0": name},
    )
    assert response.status_code == 200
    with test_client.application.app_context():
        meta = DSMetaDataRepository().model.query.filter_by(title=title).one()
        dataset = meta.data_set
        return {"id": dataset.id, "doi": meta.dataset_doi, "file": dataset.files()[0].id}


def publish_uvl(test_client, user_id, title, files) -> dict:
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


def add_to_cart(test_client, *file_ids, next_url="/"):
    return test_client.post("/dataset/cart/add", data={"file_ids": list(file_ids), "next": next_url})


def cart_page(test_client) -> str:
    return test_client.get("/dataset/cart").get_data(as_text=True)


def dataset_titled(title) -> BaseDataset:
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
def published_sources(test_client, uploads, fakenodo):
    """Two published F1 datasets, one race each, uploaded by author@example.com, and nobody logged in."""
    signup(test_client, "author@example.com")
    italia = upload_f1(test_client, ITALIA, "Monza 2024")
    singapur = upload_f1(test_client, SINGAPUR, "Singapur 2024")
    test_client.get("/logout")
    return {"italia": italia, "singapur": singapur}


@pytest.fixture
def f1_sources(test_client, published_sources):
    """The two published F1 datasets, and builder@example.com logged in."""
    signup(test_client, "builder@example.com")
    return published_sources
