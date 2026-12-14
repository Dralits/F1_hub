import logging

from splent_framework.services.BaseService import BaseService

from app.features.explore.repositories import ExploreRepository
from app.features.explore.search import SearchEngine, SearchUnavailable, build_search, read_facets, read_hits

logger = logging.getLogger(__name__)


class ExploreService(BaseService):
    def __init__(self):
        super().__init__(ExploreRepository())

    def filter(self, query="", sorting="newest", publication_type="any", tags=[], dataset_type="any", **kwargs):
        return self.repository.filter(query, sorting, publication_type, tags, dataset_type, **kwargs)

    def search(self, **criteria) -> dict:
        """Elasticsearch, with highlights and facets; the SQL search when it is not available."""
        engine = SearchEngine.from_config()
        if engine is not None:
            try:
                response = engine.search(build_search(criteria))
            except SearchUnavailable as exc:
                logger.warning("The explorer falls back to the SQL search: %s", exc)
            else:
                ids, highlights = read_hits(response)
                return {
                    "datasets": [
                        {**dataset.to_dict(), "highlight": highlights.get(dataset.id)}
                        for dataset in self.repository.get_by_ids(ids)
                    ],
                    "facets": read_facets(response),
                }
        return {"datasets": [dataset.to_dict() for dataset in self.filter(**criteria)], "facets": {}}
