"""Unit tests of the Elasticsearch request built from the explorer's criteria, and of reading its answer."""

import pytest

from app.features.explore.search import build_search, read_facets, read_hits
from app.features.f1_dataset.models import F1Dataset

pytestmark = pytest.mark.unit

UVL_RULE = {
    "bool": {
        "should": [
            {"bool": {"must_not": {"term": {"dataset_type.keyword": "uvl"}}}},
            {"exists": {"field": "uvl.models.filename"}},
        ]
    }
}


def test_without_a_query_everything_matches_best_first_with_facets():
    request = build_search({"publication_type": "any", "dataset_type": "any"})

    assert request["query"]["bool"] == {"must": {"match_all": {}}, "filter": [UVL_RULE]}
    assert request["sort"] == ["_score", {"created_at": "desc"}, {"id": "desc"}]
    assert set(request["aggs"]) == {"tags", "authors", "publication_type", "years"}
    assert "highlight" not in request


def test_a_query_searches_the_text_fields_by_relevance_and_highlights_them():
    request = build_search({"query": " leclerc ", "sorting": "oldest"})

    best_fields, prefix = request["query"]["bool"]["must"]["bool"]["should"]
    assert best_fields["multi_match"]["query"] == "leclerc"
    assert {"title^3", "files.content^1", "f1.drivers^1.5", "uvl.models.filename^1.5"} <= set(
        best_fields["multi_match"]["fields"]
    )
    assert prefix["multi_match"]["type"] == "bool_prefix"
    assert {"title", "files.content", "f1.drivers"} <= set(request["highlight"]["fields"])
    assert request["sort"] == [{"created_at": "asc"}, {"id": "asc"}]


def test_the_filters_and_the_selected_facets():
    criteria = {
        "publication_type": "book",
        "dataset_type": "f1",
        "tags": ["iot"],
        "authors": ["Alice Doe"],
        "years": [2024],
        "f1_season": "2024",
        "f1_driver": "Fernando Alonso",
        "f1_circuit": "any",
        "f1_rain": True,
    }

    assert build_search(criteria)["query"]["bool"]["filter"] == [
        {"terms": {"tags.keyword": ["iot"]}},
        {"terms": {"authors.name.keyword": ["Alice Doe"]}},
        {"terms": {"publication_type.keyword": ["book"]}},
        {"terms": {"created_year": [2024]}},
        {"terms": {"dataset_type.keyword": ["f1"]}},
        UVL_RULE,
        {"term": {"f1.seasons": "2024"}},
        {"term": {"f1.drivers.keyword": "Fernando Alonso"}},
        {"term": {"f1.has_rain": True}},
    ]


def test_reading_the_hits_keeps_their_order_and_splits_the_highlights():
    response = {
        "hits": {
            "hits": [
                {"_id": "7", "highlight": {"description": ["one", "two"], "f1.drivers": ["<mark>Leclerc</mark>"]}},
                {"_id": "3"},
            ]
        }
    }

    assert read_hits(response) == (
        [7, 3],
        {
            7: {
                "title": None,
                "description": "one … two",
                "matches": [{"label": "Drivers", "fragments": ["<mark>Leclerc</mark>"]}],
            }
        },
    )


def test_reading_the_facets():
    response = {"aggregations": {"years": {"buckets": [{"key": 2024, "doc_count": 2}]}}}

    assert read_facets(response) == {"years": [{"value": 2024, "count": 2}]}


def test_an_f1_dataset_indexes_its_lists_and_flags():
    dataset = F1Dataset(
        seasons=[2024],
        circuits=["Monza"],
        countries=["Italia"],
        drivers=["Charles Leclerc"],
        teams=["Ferrari"],
        has_rain=True,
    )

    f1 = dataset.search_document()["f1"]

    assert f1["drivers"] == ["Charles Leclerc"]
    assert f1["seasons"] == [2024]
    assert f1["has_rain"] is True
