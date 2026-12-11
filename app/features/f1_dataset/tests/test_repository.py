"""Repository-level tests for the f1_dataset feature.

These exercise the repository in isolation against a real database — no
service orchestration, no HTTP. Use the ``test_app`` fixture from
splent_framework for the app context and a fresh DB.

They check how an F1Dataset is stored: as a joined child of data_set, found
through BaseDataset, with its JSON metrics surviving the round trip.
"""

import pytest

from app.features.auth.repositories import UserRepository
from app.features.dataset.models import BaseDataset, PublicationType, UVLDataset
from app.features.dataset.repositories import BaseDatasetRepository, DSMetaDataRepository
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.repositories import F1DatasetRepository

pytestmark = pytest.mark.repository


def _metadata(title):
    return DSMetaDataRepository().create(title=title, description="d", publication_type=PublicationType.NONE)


@pytest.fixture
def owner_id(test_app, clean_database):
    with test_app.app_context():
        return UserRepository().create(email="owner@example.com", password="secret").id


def test_f1_dataset_defaults_to_empty_metrics(test_app, owner_id):
    with test_app.app_context():
        dataset = F1DatasetRepository().create(user_id=owner_id, ds_meta_data_id=_metadata("Empty").id)

        assert dataset.dataset_type == "f1"
        assert dataset.seasons == []
        assert dataset.race_summaries == []
        assert dataset.grand_prix_count == 0
        assert dataset.has_rain is False


def test_f1_dataset_round_trip_through_the_base_class(test_app, owner_id):
    with test_app.app_context():
        created = F1DatasetRepository().create(
            user_id=owner_id,
            ds_meta_data_id=_metadata("Monza").id,
            seasons=[2023, 2024],
            circuits=["Monza, Lombardía"],
            winners=["Charles Leclerc"],
            grand_prix_count=2,
            has_night_race=True,
            race_summaries=[{"grand_prix": "Gran Premio de Italia", "podium": [{"position": 1}]}],
        )
        session = BaseDatasetRepository().session
        session.expire_all()

        loaded = session.get(BaseDataset, created.id)

        assert isinstance(loaded, F1Dataset)
        assert loaded.seasons == [2023, 2024]
        assert loaded.circuits == ["Monza, Lombardía"]
        assert loaded.winners == ["Charles Leclerc"]
        assert loaded.grand_prix_count == 2
        assert loaded.has_night_race is True
        assert loaded.race_summaries[0]["podium"] == [{"position": 1}]


def test_base_repository_lists_both_types(test_app, owner_id):
    with test_app.app_context():
        F1DatasetRepository().create(user_id=owner_id, ds_meta_data_id=_metadata("F1").id)
        BaseDatasetRepository().session.add(UVLDataset(user_id=owner_id, ds_meta_data_id=_metadata("UVL").id))
        BaseDatasetRepository().session.commit()

        datasets = BaseDatasetRepository().session.query(BaseDataset).all()

        assert sorted(type(dataset).__name__ for dataset in datasets) == ["F1Dataset", "UVLDataset"]
        assert F1DatasetRepository().count() == 1


def test_apply_metrics_replaces_every_metric(test_app, owner_id):
    with test_app.app_context():
        dataset = F1DatasetRepository().create(user_id=owner_id, ds_meta_data_id=_metadata("Monza").id)
        metrics = {column: getattr(dataset, column) for column in F1Dataset.METRIC_COLUMNS}
        metrics.update(seasons=[2024], grand_prix_count=1, has_rain=True, race_summaries=[{"grand_prix": "x"}])

        dataset.apply_metrics(metrics)
        F1DatasetRepository().session.commit()
        F1DatasetRepository().session.expire_all()

        reloaded = F1DatasetRepository().get_by_id(dataset.id)
        assert reloaded.get_metrics() == metrics


def test_deleting_an_f1_dataset_removes_its_child_row(test_app, owner_id):
    with test_app.app_context():
        dataset = F1DatasetRepository().create(user_id=owner_id, ds_meta_data_id=_metadata("Gone").id)

        dataset.delete()

        assert F1DatasetRepository().count() == 0
        assert BaseDatasetRepository().count() == 0
