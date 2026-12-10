"""POST /explore: Elasticsearch first, the SQL search as fallback."""

import pytest

from app.features.explore.tests.conftest import make_uvl_dataset

pytestmark = pytest.mark.integration


def test_the_results_come_in_the_engine_order_with_highlights_and_facets(test_client, clean_database, fake_search):
    with test_client.application.app_context():
        older = make_uvl_dataset("Smart Home").id
        newer = make_uvl_dataset("Home Banking").id
    fake_search.response = {
        "hits": {
            "hits": [
                {"_id": str(newer), "highlight": {"title": ["<mark>Home</mark> Banking"]}},
                {"_id": "999"},
                {"_id": str(older)},
            ]
        },
        "aggregations": {"tags": {"buckets": [{"key": "home", "doc_count": 2}]}},
    }

    payload = test_client.post("/explore", json={"query": "home", "tags": ["home"]}).get_json()

    assert [dataset["id"] for dataset in payload["datasets"]] == [newer, older]  # 999 is no longer in the database.
    assert payload["datasets"][0]["highlight"] == {
        "title": "<mark>Home</mark> Banking",
        "description": None,
        "matches": [],
    }
    assert payload["datasets"][1]["highlight"] is None
    assert payload["facets"] == {"tags": [{"value": "home", "count": 2}]}
    assert {"terms": {"tags.keyword": ["home"]}} in fake_search.searches[0]["query"]["bool"]["filter"]


def test_the_sql_search_answers_when_elasticsearch_is_down(test_client, clean_database, fake_search):
    with test_client.application.app_context():
        make_uvl_dataset("Smart Home", "home automation")
        make_uvl_dataset("Car Configurator", "vehicles")
    fake_search.down = True

    payload = test_client.post("/explore", json={"query": "home"}).get_json()

    assert [dataset["title"] for dataset in payload["datasets"]] == ["Smart Home"]
    assert payload["facets"] == {}
