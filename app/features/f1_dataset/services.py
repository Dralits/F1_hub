from app.features.f1_dataset.repositories import F1DatasetRepository
from splent_framework.services.BaseService import BaseService


class F1DatasetService(BaseService):
    def __init__(self):
        super().__init__(F1DatasetRepository())
