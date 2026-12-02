"""Tests for fakenodo's storage, in memory and in a JSON file.

fakenodo stores nothing in the application database, so these need neither
the app nor MariaDB.
"""

import json

import pytest

from app.features.fakenodo.repositories import FakenodoRepository

pytestmark = pytest.mark.repository


@pytest.fixture(params=["memory", "json"])
def repository(request, tmp_path):
    if request.param == "memory":
        return FakenodoRepository()
    return FakenodoRepository(str(tmp_path / "fakenodo" / "depositions.json"))


def test_next_id_counts_up_from_one(repository):
    assert [repository.next_id() for _ in range(3)] == [1, 2, 3]


def test_save_then_get_round_trips_a_deposition(repository):
    repository.save({"id": 4, "metadata": {"title": "t"}, "files": []})

    assert repository.get(4) == {"id": 4, "metadata": {"title": "t"}, "files": []}
    assert repository.get(5) is None


def test_get_returns_a_copy_that_does_not_write_through(repository):
    repository.save({"id": 1, "metadata": {"title": "original"}, "files": []})

    repository.get(1)["metadata"]["title"] = "changed"

    assert repository.get(1)["metadata"]["title"] == "original"


def test_all_is_ordered_by_id(repository):
    for deposition_id in (3, 1, 2):
        repository.save({"id": deposition_id, "files": []})

    assert [d["id"] for d in repository.all()] == [1, 2, 3]


def test_delete_removes_and_reports_whether_it_existed(repository):
    repository.save({"id": 1, "files": []})

    assert repository.delete(1) is True
    assert repository.get(1) is None
    assert repository.delete(1) is False


def test_clear_empties_the_store_and_restarts_ids(repository):
    repository.next_id()
    repository.save({"id": 1, "files": []})

    repository.clear()

    assert repository.all() == []
    assert repository.next_id() == 1


def test_json_storage_survives_a_new_repository_instance(tmp_path):
    path = str(tmp_path / "depositions.json")
    first = FakenodoRepository(path)
    first.save({"id": first.next_id(), "files": []})

    # What happens when the dev server reloads: a new process, same file.
    second = FakenodoRepository(path)

    assert [d["id"] for d in second.all()] == [1]
    assert second.next_id() == 2


def test_json_storage_writes_valid_json_without_leftover_temp_files(tmp_path):
    path = tmp_path / "depositions.json"
    repository = FakenodoRepository(str(path))
    repository.save({"id": 1, "files": []})

    assert json.loads(path.read_text(encoding="utf-8"))["depositions"]["1"] == {"id": 1, "files": []}
    assert [p.name for p in tmp_path.iterdir()] == ["depositions.json"]


def test_an_unreadable_json_file_starts_an_empty_store(tmp_path):
    path = tmp_path / "depositions.json"
    path.write_text("{ not json", encoding="utf-8")
    repository = FakenodoRepository(str(path))

    assert repository.all() == []
    repository.save({"id": repository.next_id(), "files": []})
    assert [d["id"] for d in FakenodoRepository(str(path)).all()] == [1]
