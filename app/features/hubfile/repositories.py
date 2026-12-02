from splent_framework.repositories.BaseRepository import BaseRepository
from sqlalchemy import func

from app import db
from app.features.auth.models import User
from app.features.dataset.models import BaseDataset
from app.features.hubfile.models import Hubfile, HubfileDownloadRecord, HubfileViewRecord


class HubfileRepository(BaseRepository):
    def __init__(self):
        super().__init__(Hubfile)

    def get_owner_user_by_hubfile(self, hubfile: Hubfile) -> User:
        return (
            db.session.query(User)
            .join(BaseDataset, BaseDataset.user_id == User.id)
            .filter(BaseDataset.id == hubfile.data_set_id)
            .first()
        )

    def get_dataset_by_hubfile(self, hubfile: Hubfile) -> BaseDataset:
        return db.session.query(BaseDataset).filter(BaseDataset.id == hubfile.data_set_id).first()


class HubfileViewRecordRepository(BaseRepository):
    def __init__(self):
        super().__init__(HubfileViewRecord)

    def total_hubfile_views(self) -> int:
        return self.model.query.with_entities(func.count(self.model.id)).scalar() or 0

    def find_by_user_file_cookie(self, user_id, file_id: int, cookie: str):
        return self.model.query.filter_by(user_id=user_id, file_id=file_id, view_cookie=cookie).first()


class HubfileDownloadRecordRepository(BaseRepository):
    def __init__(self):
        super().__init__(HubfileDownloadRecord)

    def total_hubfile_downloads(self) -> int:
        return self.model.query.with_entities(func.count(self.model.id)).scalar() or 0

    def find_by_user_file_cookie(self, user_id, file_id: int, cookie: str):
        return self.model.query.filter_by(user_id=user_id, file_id=file_id, download_cookie=cookie).first()
