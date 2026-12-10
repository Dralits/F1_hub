"""Tests of the F1 example files and of F1DatasetSeeder.

The example files hold real results of the 2024 season, so besides being
valid they are checked against known facts of each race.
"""

import shutil
from pathlib import Path

import pytest

from app.features.auth.seeders import AuthSeeder
from app.features.dataset.models import BaseDataset
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.seeders import F1_DATASETS, F1DatasetSeeder
from app.features.f1_dataset.validators import validate_dataset_files, validate_f1_csv

EXAMPLES = Path(__file__).parents[1] / "f1_examples"
EXAMPLE_FILES = sorted(path.name for path in EXAMPLES.glob("*.csv"))

# Grand Prix: (laps, winner, night, rain, safety car, red flag)
RACES_2024 = {
    "Gran Premio de Mónaco": (78, "Charles Leclerc", False, False, False, True),
    "Gran Premio de Canadá": (70, "Max Verstappen", False, True, True, False),
    "Gran Premio de Italia": (53, "Charles Leclerc", False, False, False, False),
    "Gran Premio de Singapur": (62, "Lando Norris", True, False, False, False),
    "Gran Premio de São Paulo": (69, "Max Verstappen", False, True, True, True),
    "Gran Premio de Las Vegas": (50, "George Russell", True, False, False, False),
}


@pytest.mark.unit
@pytest.mark.parametrize("name", EXAMPLE_FILES)
def test_example_file_is_valid(name):
    result = validate_f1_csv(str(EXAMPLES / name))

    assert result.errors == []
    for race in result.races:
        assert race["drivers"] == 20


@pytest.mark.unit
def test_example_files_hold_the_expected_races():
    races = [race for name in EXAMPLE_FILES for race in validate_f1_csv(str(EXAMPLES / name)).races]

    assert sorted(race["grand_prix"] for race in races) == sorted(RACES_2024)
    for race in races:
        laps, winner, night, rain, safety_car, red_flag = RACES_2024[race["grand_prix"]]
        assert race["season"] == 2024
        assert race["laps"] == laps
        assert race["winner"]["driver"] == winner
        assert (race["night"], race["rain"], race["safety_car"], race["red_flag"]) == (
            night,
            rain,
            safety_car,
            red_flag,
        )


@pytest.mark.unit
def test_every_example_file_is_used_by_one_seeded_dataset():
    seeded = [name for data in F1_DATASETS for name in data["files"]]

    assert sorted(seeded) == EXAMPLE_FILES


@pytest.mark.unit
@pytest.mark.parametrize("data", F1_DATASETS, ids=lambda data: data["title"])
def test_files_of_each_seeded_dataset_are_valid_together(data):
    metrics, errors = validate_dataset_files([(name, str(EXAMPLES / name)) for name in data["files"]])

    assert errors == []
    assert metrics["grand_prix_count"] == 2


@pytest.fixture
def working_dir(monkeypatch, tmp_path):
    """A WORKING_DIR with the example files where the seeder looks for them."""
    shutil.copytree(EXAMPLES, tmp_path / "app" / "features" / "f1_dataset" / "f1_examples")
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.integration
def test_seeder_needs_the_users(test_client, working_dir):
    with test_client.application.app_context():
        with pytest.raises(Exception, match="Users not found"):
            F1DatasetSeeder().run()


@pytest.mark.integration
def test_seeder_creates_the_f1_datasets_with_their_metrics_and_files(test_client, working_dir):
    with test_client.application.app_context():
        AuthSeeder().run()
        F1DatasetSeeder().run()

        datasets = F1Dataset.query.order_by(F1Dataset.id).all()
        assert [dataset.ds_meta_data.title for dataset in datasets] == [data["title"] for data in F1_DATASETS]
        assert BaseDataset.query.count() == len(F1_DATASETS)

        europe, night, rain = datasets
        assert europe.countries == ["Italia", "Mónaco"]
        assert europe.winners == ["Charles Leclerc"]
        assert europe.has_red_flag is True and europe.has_rain is False
        assert night.has_night_race is True and night.has_safety_car is False
        assert night.winners == ["George Russell", "Lando Norris"]
        assert rain.has_rain is True and rain.has_safety_car is True
        assert rain.total_laps == 70 + 69
        assert europe.user_id != night.user_id

        for dataset, data in zip(datasets, F1_DATASETS):
            assert dataset.ds_meta_data.dataset_doi
            assert len(dataset.ds_meta_data.authors) == 1
            assert [hubfile.name for hubfile in dataset.hubfiles] == data["files"]
            folder = working_dir / "uploads" / f"user_{dataset.user_id}" / f"dataset_{dataset.id}"
            for hubfile in dataset.hubfiles:
                assert (folder / hubfile.name).stat().st_size == hubfile.size
                assert len(hubfile.checksum) == 32
