from splent_framework.repositories.BaseRepository import BaseRepository

from app.features.dataset.models import DSMetaData
from app.features.f1_dataset.models import F1Dataset


class F1DatasetRepository(BaseRepository):
    def __init__(self):
        super().__init__(F1Dataset)

    def get_synchronized(self) -> list[F1Dataset]:
        return self.model.query.join(DSMetaData).filter(DSMetaData.dataset_doi.isnot(None)).all()
