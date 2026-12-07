"""Service-level tests for the f1_dataset feature.

These exercise services and repositories against a real database, without
going through the HTTP layer. Use the ``test_app`` fixture (provides an app
context + reset DB) from splent_framework.

They cover how the metrics of a dataset are computed from all its files.
The whole upload, through the routes, is in test_integration.py.
"""

import pytest

from app.features.f1_dataset.tests.conftest import DATA
from app.features.f1_dataset.validators import validate_dataset_files

pytestmark = pytest.mark.service

ITALIA = ("gp_italia_2024.csv", str(DATA / "gp_italia_2024.csv"))
SINGAPUR = ("gp_singapur_2024.csv", str(DATA / "gp_singapur_2024.csv"))
INVALID = ("invalid_gp.csv", str(DATA / "invalid_gp.csv"))


def test_metrics_combine_every_file(test_app):
    with test_app.app_context():
        metrics, errors = validate_dataset_files([ITALIA, SINGAPUR])

    assert errors == []
    assert metrics["grand_prix_count"] == 2
    assert metrics["total_rows"] == 9
    assert metrics["total_laps"] == 115
    assert metrics["seasons"] == [2024]
    assert metrics["countries"] == ["Italia", "Singapur"]
    assert metrics["winners"] == ["Charles Leclerc", "Lando Norris"]
    assert metrics["has_rain"] is True
    assert metrics["has_red_flag"] is True
    assert [race["grand_prix"] for race in metrics["race_summaries"]] == [
        "Gran Premio de Italia",
        "Gran Premio de Singapur",
    ]


def test_metrics_do_not_depend_on_the_order_of_the_files(test_app):
    with test_app.app_context():
        forward, _ = validate_dataset_files([ITALIA, SINGAPUR])
        backward, _ = validate_dataset_files([SINGAPUR, ITALIA])

    for column in ("seasons", "circuits", "countries", "drivers", "teams", "winners", "total_laps"):
        assert forward[column] == backward[column]


def test_errors_name_the_file_they_come_from(test_app):
    with test_app.app_context():
        metrics, errors = validate_dataset_files([ITALIA, INVALID])

    assert metrics is None
    assert errors
    assert all(error.startswith("invalid_gp.csv: ") for error in errors)


def test_a_grand_prix_cannot_repeat_across_files(test_app):
    with test_app.app_context():
        metrics, errors = validate_dataset_files([ITALIA, ("copia.csv", ITALIA[1])])

    assert metrics is None
    assert errors == [
        "copia.csv: el Gran Premio 'Gran Premio de Italia' (2024) ya está en gp_italia_2024.csv."
    ]
