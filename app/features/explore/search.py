"""The explorer's search on Elasticsearch: the index, its documents and the queries.

``ELASTICSEARCH_URL`` turns it on. Without it, or while Elasticsearch does not
answer, the explorer uses the SQL search. See doc/elasticsearch.md.
"""

import os
import time

from elasticsearch import ApiError, Elasticsearch, TransportError, helpers
from flask import current_app

from app.features.explore.repositories import _dataset_classes

INDEX = "f1hub-datasets"
MAX_RESULTS = 1000  # The whole list comes in one answer, as with the SQL search.
MAX_FILE_CHARS = 100_000  # Only the start of a big file is indexed.

INDEX_DEFINITION = {
    "settings": {
        # Lowercased and without accents, so "perez" finds "Pérez", as in the SQL search.
        "analysis": {
            "analyzer": {
                "folding": {"type": "custom", "tokenizer": "standard", "filter": ["lowercase", "asciifolding"]}
            }
        }
    },
    "mappings": {
        "date_detection": False,  # A tag or a title such as "2024" stays text.
        # Every text is searched by words, and kept whole in .keyword for the facets and filters.
        "dynamic_templates": [
            {
                "texts": {
                    "match_mapping_type": "string",
                    "mapping": {
                        "type": "text",
                        "analyzer": "folding",
                        "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
                    },
                }
            }
        ],
        "properties": {"id": {"type": "integer"}, "created_at": {"type": "date"}},
    },
}

SORTS = {
    "relevance": ["_score", {"created_at": "desc"}, {"id": "desc"}],
    "newest": [{"created_at": "desc"}, {"id": "desc"}],
    "oldest": [{"created_at": "asc"}, {"id": "asc"}],
}

# Facet -> field counted. A value selected comes back as a criterion of the same name.
FACETS = {
    "tags": "tags.keyword",
    "authors": "authors.name.keyword",
    "publication_type": "publication_type.keyword",
    "years": "created_year",
}


class SearchUnavailable(Exception):
    """Elasticsearch does not answer, or rejected the request."""


class SearchEngine:
    def __init__(self, url: str):
        self.url = url
        self.client = Elasticsearch(url, request_timeout=3, max_retries=0)

    @classmethod
    def from_config(cls):
        """The engine the app is configured with, or None when the search is off."""
        url = current_app.config.get("ELASTICSEARCH_URL")
        return cls(url) if url else None

    def _call(self, operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (ApiError, TransportError, helpers.BulkIndexError) as exc:
            raise SearchUnavailable(f"Elasticsearch at {self.url}: {exc}") from exc

    def wait_until_available(self, seconds: float) -> bool:
        """Elasticsearch takes a while to start: ask until it answers, for up to ``seconds``."""
        deadline = time.monotonic() + seconds
        while not self.client.ping():
            if time.monotonic() >= deadline:
                return False
            time.sleep(2)
        return True

    def search(self, body: dict) -> dict:
        return self._call(self.client.search, index=INDEX, **body)

    def write(self, documents: list[dict], deleted_ids) -> None:
        """Index ``documents`` and remove ``deleted_ids``. Nothing is written until the index is built."""
        if not self._call(self.client.indices.exists, index=INDEX):
            return
        actions = [{"_id": doc["id"], "_source": doc} for doc in documents]
        actions += [{"_op_type": "delete", "_id": dataset_id} for dataset_id in deleted_ids]
        # 404: removing a dataset the index did not have.
        self._call(helpers.bulk, self.client, actions, index=INDEX, refresh=True, ignore_status=404)

    def rebuild(self, documents: list[dict]) -> int:
        """Replace the index with a new one holding ``documents``. Returns how many it holds."""
        self._call(self.client.options(ignore_status=404).indices.delete, index=INDEX)
        self._call(self.client.indices.create, index=INDEX, **INDEX_DEFINITION)
        actions = [{"_id": doc["id"], "_source": doc} for doc in documents]
        count, _ = self._call(helpers.bulk, self.client, actions, index=INDEX, refresh=True)
        return count


def text_fields() -> dict[str, tuple[str, float]]:
    """Every field the text search reads: ``{field: (label shown with a match, boost)}``."""
    fields = {
        "title": ("Title", 3),
        "description": ("Description", 2),
        "authors.name": ("Author", 2),
        "authors.affiliation": ("Affiliation", 1),
        "tags": ("Tag", 2),
        "files.name": ("File", 1.5),
        "files.content": ("File contents", 1),
    }
    for dataset_class in _dataset_classes():
        fields.update(dataset_class.search_text_fields())
    return fields


def build_document(dataset) -> dict:
    meta = dataset.ds_meta_data
    return {
        "id": dataset.id,
        "dataset_type": dataset.dataset_type,
        "title": meta.title,
        "description": meta.description,
        "authors": [{"name": author.name, "affiliation": author.affiliation} for author in meta.authors],
        "tags": [tag.strip() for tag in (meta.tags or "").split(",") if tag.strip()],
        "publication_type": meta.publication_type.value,
        "created_at": dataset.created_at.isoformat(),
        "created_year": dataset.created_at.year,
        "files": [{"name": hubfile.name, "content": read_file(dataset, hubfile.name)} for hubfile in dataset.files()],
        **dataset.search_document(),
    }


def read_file(dataset, name: str) -> str:
    from app.features.dataset.services import DataSetService

    try:
        path = os.path.join(DataSetService.dataset_folder(dataset), name)
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read(MAX_FILE_CHARS)
    except OSError:
        return ""  # Not on disk: indexed without its contents.


def build_search(criteria: dict) -> dict:
    """The request for the explorer's criteria: ``query``, ``sorting``, the selects and facets..."""
    text = (criteria.get("query") or "").strip()
    fields = text_fields()
    boosted = [f"{field}^{boost}" for field, (_, boost) in fields.items()]
    filters = []
    for name, field in {**FACETS, "dataset_type": "dataset_type.keyword"}.items():
        value = criteria.get(name)
        if value not in (None, "", "any", []):
            filters.append({"terms": {field: value if isinstance(value, list) else [value]}})
    for dataset_class in _dataset_classes():
        filters += dataset_class.search_filters(criteria)
    request = {
        "query": {"bool": {"must": {"match_all": {}}, "filter": filters}},
        "sort": SORTS.get(criteria.get("sorting"), SORTS["relevance"]),
        "size": MAX_RESULTS,
        "source": False,  # The datasets are read from the database.
        "aggs": {name: {"terms": {"field": field}} for name, field in FACETS.items()},
    }
    if text:
        request["query"]["bool"]["must"] = {
            "bool": {
                "should": [
                    {"multi_match": {"query": text, "fields": boosted}},
                    # The last word as a prefix too, so results come while typing ("lecl" finds Leclerc).
                    {"multi_match": {"query": text, "fields": boosted, "type": "bool_prefix"}},
                ]
            }
        }
        request["highlight"] = {
            "pre_tags": ["<mark>"],
            "post_tags": ["</mark>"],
            "encoder": "html",  # Escapes the text, so only the <mark> tags reach the page as HTML.
            "fields": {field: {} for field in fields},
        }
    return request


def read_hits(response: dict) -> tuple[list[int], dict[int, dict]]:
    """The ids found, best first, and what matched in each: its ``title``, ``description`` and other ``matches``."""
    labels = {field: label for field, (label, _) in text_fields().items()}
    ids, highlights = [], {}
    for hit in response["hits"]["hits"]:
        dataset_id = int(hit["_id"])
        ids.append(dataset_id)
        fragments = hit.get("highlight")
        if fragments:
            highlights[dataset_id] = {
                "title": fragments.pop("title", [None])[0],
                "description": " … ".join(fragments.pop("description", [])) or None,
                "matches": [
                    {"label": labels.get(field, field), "fragments": texts} for field, texts in fragments.items()
                ],
            }
    return ids, highlights


def read_facets(response: dict) -> dict[str, list[dict]]:
    return {
        name: [{"value": bucket["key"], "count": bucket["doc_count"]} for bucket in aggregation["buckets"]]
        for name, aggregation in response.get("aggregations", {}).items()
    }
