import re

import unidecode
from splent_framework.repositories.BaseRepository import BaseRepository
from sqlalchemy import or_

from app.features.dataset.models import Author, BaseDataset, DSMetaData, PublicationType


def _dataset_classes() -> list[type[BaseDataset]]:
    """BaseDataset and every subclass mapped to a dataset type."""
    return [mapper.class_ for mapper in BaseDataset.__mapper__.self_and_descendants]


class ExploreRepository(BaseRepository):
    def __init__(self):
        super().__init__(BaseDataset)

    def get_by_ids(self, ids: list[int]) -> list[BaseDataset]:
        """The datasets with these ids, in the same order. Ids no longer in the database are skipped."""
        datasets = {dataset.id: dataset for dataset in self.model.query.filter(self.model.id.in_(ids))}
        return [datasets[dataset_id] for dataset_id in ids if dataset_id in datasets]

    def filter(self, query="", sorting="newest", publication_type="any", tags=[], dataset_type="any", **kwargs):
        normalized_query = unidecode.unidecode(query).lower()
        cleaned_query = re.sub(r'[,.":\'()\[\]^;!¡¿?]', "", normalized_query)

        filters = []
        for word in cleaned_query.split():
            filters.append(DSMetaData.title.ilike(f"%{word}%"))
            filters.append(DSMetaData.description.ilike(f"%{word}%"))
            filters.append(Author.name.ilike(f"%{word}%"))
            filters.append(Author.affiliation.ilike(f"%{word}%"))
            filters.append(Author.orcid.ilike(f"%{word}%"))
            filters.append(DSMetaData.tags.ilike(f"%{word}%"))
            for dataset_class in _dataset_classes():
                filters.extend(dataset_class.search_conditions(word))

        datasets = (
            self.model.query.join(BaseDataset.ds_meta_data)
            .join(DSMetaData.authors)
            .filter(DSMetaData.dataset_doi.isnot(None))
            .distinct()
        )
        if filters:
            datasets = datasets.filter(or_(*filters))
        for dataset_class in _dataset_classes():
            for condition in dataset_class.explore_conditions(kwargs):
                datasets = datasets.filter(condition)

        if dataset_type and dataset_type != "any":
            datasets = datasets.filter(BaseDataset.dataset_type == dataset_type)

        if publication_type != "any":
            matching_type = None
            for member in PublicationType:
                if member.value.lower() == publication_type:
                    matching_type = member
                    break

            if matching_type is not None:
                datasets = datasets.filter(DSMetaData.publication_type == matching_type.name)

        if tags:
            datasets = datasets.filter(or_(*(DSMetaData.tags.ilike(f"%{tag}%") for tag in tags)))

        if sorting == "oldest":
            datasets = datasets.order_by(self.model.created_at.asc(), self.model.id.asc())
        else:
            datasets = datasets.order_by(self.model.created_at.desc(), self.model.id.desc())

        return datasets.all()
