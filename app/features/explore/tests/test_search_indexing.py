"""The index follows the database: what each commit writes to it, and the reindex commands."""

import logging

import pytest
from flask import Response

from app import db
from app.features.explore.tests.conftest import make_uvl_dataset

pytestmark = pytest.mark.service


def test_a_published_dataset_is_indexed_with_its_authors_files_and_models(test_app, clean_database, fake_search):
    with test_app.app_context():
        dataset = make_uvl_dataset("Smart Home", tags="iot, home", files={"smart_home.uvl": "features\n    Thermostat"})

        document = fake_search.documents[dataset.id]
        assert document["title"] == "Smart Home"
        assert document["authors"] == [{"name": "Alice Doe", "affiliation": "Some University"}]
        assert document["tags"] == ["iot", "home"]
        assert document["publication_type"] == "article"
        assert document["created_year"] == 2024
        assert document["files"] == [{"name": "smart_home.uvl", "content": "features\n    Thermostat"}]
        assert document["uvl"]["models"][0]["filename"] == "smart_home.uvl"


def test_a_dataset_enters_the_index_when_published_and_follows_its_edits(test_app, clean_database, fake_search):
    with test_app.app_context():
        dataset = make_uvl_dataset("Draft", doi=None)
        assert fake_search.documents == {}

        dataset.ds_meta_data.dataset_doi = "10.1234/published"
        db.session.commit()
        assert set(fake_search.documents) == {dataset.id}

        dataset.ds_meta_data.title = "Published"
        db.session.commit()
        assert fake_search.documents[dataset.id]["title"] == "Published"


def test_a_deleted_dataset_leaves_the_index(test_app, clean_database, fake_search):
    with test_app.app_context():
        kept = make_uvl_dataset("Kept")
        gone = make_uvl_dataset("Gone")

        gone.delete()

        assert set(fake_search.documents) == {kept.id}


def test_a_commit_succeeds_while_elasticsearch_is_down(test_app, clean_database, fake_search, caplog):
    fake_search.down = True
    with test_app.app_context(), caplog.at_level(logging.WARNING):
        dataset = make_uvl_dataset("Smart Home")

        assert dataset.id is not None
        assert "Search index not updated" in caplog.text


def test_inside_a_request_the_index_waits_for_the_view_to_finish(test_app, clean_database, fake_search):
    """An edit moves the new files into the dataset folder after committing, and their contents are indexed."""
    with test_app.test_request_context("/dataset/edit", method="POST"):
        dataset = make_uvl_dataset("Smart Home")
        dataset.ds_meta_data.title = "Smarter Home"
        db.session.commit()
        assert fake_search.writes == 0

        test_app.process_response(Response())

        assert fake_search.writes == 1
        assert fake_search.documents[dataset.id]["title"] == "Smarter Home"


def test_the_reindex_command(test_app, clean_database, fake_search):
    with test_app.app_context():
        published_id = make_uvl_dataset("Published").id
        make_uvl_dataset("Draft", doi=None)
    runner = test_app.test_cli_runner()

    result = runner.invoke(args=["search-reindex"])
    assert result.exit_code == 0
    assert "Indexed 1 datasets." in result.output
    assert set(fake_search.documents) == {published_id}

    fake_search.down = True
    result = runner.invoke(args=["search-reindex", "--wait", "1"])
    assert result.exit_code == 1
    assert "did not answer in 1 seconds" in result.output


def test_the_rosemary_reindex_command(test_app, clean_database, fake_search):
    # Rosemary is installed in the containers and the VM, not in every test run.
    command = pytest.importorskip("rosemary.commands.search_reindex").search_reindex

    result = test_app.test_cli_runner().invoke(command)

    assert result.exit_code == 0
    assert "Indexed 0 datasets." in result.output
