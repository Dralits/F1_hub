from splent_framework.repositories.BaseRepository import BaseRepository

from app.features.f1_dataset.models import F1Dataset


class F1DatasetRepository(BaseRepository):
    def __init__(self):
        super().__init__(F1Dataset)
