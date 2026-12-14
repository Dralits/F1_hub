import os
from datetime import datetime

import pytest

from app import db
from app.features.auth.models import User
from app.features.dataset.models import Author, DSMetaData, PublicationType, UVLDataset
from app.features.explore.search import SearchEngine, SearchUnavailable
from app.features.featuremodel.models import FeatureModel, FMMetaData
from app.features.hubfile.models import Hubfile


class FakeEngine:
    """Stands in for Elasticsearch: keeps the indexed documents and answers searches with ``response``."""

    url = "http://fake-elasticsearch:9200"

    def __init__(self):
        self.documents = {}
        self.writes = 0
        self.searches = []
        self.response = {"hits": {"hits": []}, "aggregations": {}}
        self.down = False

    def _check(self):
        if self.down:
            raise SearchUnavailable("Elasticsearch is down")

    def write(self, documents, deleted_ids):
        self._check()
        self.writes += 1
        self.documents.update({doc["id"]: doc for doc in documents})
        for dataset_id in deleted_ids:
            self.documents.pop(dataset_id, None)

    def rebuild(self, documents):
        self._check()
        self.documents = {doc["id"]: doc for doc in documents}
        return len(documents)

    def search(self, body):
        self._check()
        self.searches.append(body)
        return self.response

    def wait_until_available(self, seconds):
        return not self.down


@pytest.fixture
def fake_search(test_app, monkeypatch):
    fake = FakeEngine()
    monkeypatch.setitem(test_app.config, "ELASTICSEARCH_URL", fake.url)
    monkeypatch.setattr(SearchEngine, "from_config", classmethod(lambda cls: fake))
    return fake


@pytest.fixture(autouse=True)
def uploads(monkeypatch, tmp_path):
    """Dataset folders under ``tmp_path``, where make_uvl_dataset writes the files that get indexed."""
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    return tmp_path / "uploads"


def make_uvl_dataset(title, description="a description", tags="", doi="10.1234/uvl", files=None):
    """A UVL dataset with one feature model per ``files`` entry (name -> contents), committed."""
    user = User.query.filter_by(email="owner@example.com").first()
    if user is None:
        user = User(email="owner@example.com", password="ownerpass")
        db.session.add(user)
    meta = DSMetaData(
        title=title,
        description=description,
        publication_type=PublicationType.JOURNAL_ARTICLE,
        dataset_doi=doi,
        tags=tags,
        authors=[Author(name="Alice Doe", affiliation="Some University")],
    )
    dataset = UVLDataset(user=user, ds_meta_data=meta, created_at=datetime(2024, 1, 1))
    db.session.add(dataset)
    db.session.flush()
    for name, content in (files or {"model.uvl": "features\n    Root"}).items():
        fm_meta = FMMetaData(
            uvl_filename=name, title=f"{title} model", description="", publication_type=PublicationType.NONE
        )
        feature_model = FeatureModel(data_set_id=dataset.id, fm_meta_data=fm_meta)
        db.session.add(
            Hubfile(name=name, checksum="x", size=len(content), data_set_id=dataset.id, feature_model=feature_model)
        )
        folder = os.path.join(os.environ["WORKING_DIR"], "uploads", f"user_{user.id}", f"dataset_{dataset.id}")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as file:
            file.write(content)
    db.session.commit()
    return dataset
