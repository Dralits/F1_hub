import re

import unidecode
from splent_framework.repositories.BaseRepository import BaseRepository
from sqlalchemy import or_

from app.features.dataset.models import Author, BaseDataset, DSMetaData, PublicationType
from app.features.featuremodel.models import FeatureModel, FMMetaData


class ExploreRepository(BaseRepository):
    def __init__(self):
        super().__init__(BaseDataset)

    def filter(self, query="", sorting="newest", publication_type="any", tags=[], **kwargs):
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
            filters.append(FMMetaData.uvl_filename.ilike(f"%{word}%"))
            filters.append(FMMetaData.title.ilike(f"%{word}%"))
            filters.append(FMMetaData.description.ilike(f"%{word}%"))
            filters.append(FMMetaData.publication_doi.ilike(f"%{word}%"))
            filters.append(FMMetaData.tags.ilike(f"%{word}%"))

        datasets = (
            self.model.query.join(BaseDataset.ds_meta_data)
            .join(DSMetaData.authors)
            .outerjoin(FeatureModel, FeatureModel.data_set_id == BaseDataset.id)
            .outerjoin(FMMetaData, FeatureModel.fm_meta_data_id == FMMetaData.id)
            .filter(or_(*filters))
            .filter(DSMetaData.dataset_doi.isnot(None))
            .filter(
                or_(
                    BaseDataset.dataset_type != "uvl",
                    FeatureModel.id.isnot(None),
                )
            )
            .distinct()
        )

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
