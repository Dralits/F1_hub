from app.features.f1_dataset.models import F1Dataset
from splent_framework.repositories.BaseRepository import BaseRepository


class F1DatasetRepository(BaseRepository):
    def __init__(self):
        super().__init__(F1Dataset)
