import os
from datetime import datetime, timezone
from enum import Enum

from flask import request
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy import or_

from app import db


class PublicationType(Enum):
    NONE = "none"
    ANNOTATION_COLLECTION = "annotationcollection"
    BOOK = "book"
    BOOK_SECTION = "section"
    CONFERENCE_PAPER = "conferencepaper"
    DATA_MANAGEMENT_PLAN = "datamanagementplan"
    JOURNAL_ARTICLE = "article"
    PATENT = "patent"
    PREPRINT = "preprint"
    PROJECT_DELIVERABLE = "deliverable"
    PROJECT_MILESTONE = "milestone"
    PROPOSAL = "proposal"
    REPORT = "report"
    SOFTWARE_DOCUMENTATION = "softwaredocumentation"
    TAXONOMIC_TREATMENT = "taxonomictreatment"
    TECHNICAL_NOTE = "technicalnote"
    THESIS = "thesis"
    WORKING_PAPER = "workingpaper"
    OTHER = "other"


class Author(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    affiliation = db.Column(db.String(120))
    orcid = db.Column(db.String(120))
    ds_meta_data_id = db.Column(db.Integer, db.ForeignKey("ds_meta_data.id"))
    fm_meta_data_id = db.Column(db.Integer, db.ForeignKey("fm_meta_data.id"))

    def to_dict(self):
        return {"name": self.name, "affiliation": self.affiliation, "orcid": self.orcid}


class DSMetrics(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    number_of_models = db.Column(db.String(120))
    number_of_features = db.Column(db.String(120))

    def __repr__(self):
        return f"DSMetrics<models={self.number_of_models}, features={self.number_of_features}>"


class DSMetaData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    deposition_id = db.Column(db.Integer)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    publication_type = db.Column(SQLAlchemyEnum(PublicationType), nullable=False)
    publication_doi = db.Column(db.String(120))
    dataset_doi = db.Column(db.String(120))
    tags = db.Column(db.String(120))
    ds_metrics_id = db.Column(db.Integer, db.ForeignKey("ds_metrics.id"))
    ds_metrics = db.relationship("DSMetrics", uselist=False, backref="ds_meta_data", cascade="all, delete")
    authors = db.relationship("Author", backref="ds_meta_data", lazy=True, cascade="all, delete")


class BaseDataset(db.Model):
    __tablename__ = "data_set"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    ds_meta_data_id = db.Column(db.Integer, db.ForeignKey("ds_meta_data.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    dataset_type = db.Column(db.String(50), nullable=False, default="base")

    ds_meta_data = db.relationship("DSMetaData", backref=db.backref("data_set", uselist=False))
    hubfiles = db.relationship("Hubfile", backref="data_set", lazy=True, cascade="all, delete-orphan")

    __mapper_args__ = {
        "polymorphic_identity": "base",
        "polymorphic_on": dataset_type,
    }

    def name(self):
        return self.ds_meta_data.title

    def get_dataset_type_label(self) -> str:
        return "Dataset"

    def get_zenodo_keywords(self) -> list[str]:
        return ["f1hub"]

    # Hooks of the edit flow, which each type of dataset overrides.

    def get_file_extension(self) -> str:
        return ""

    def check_files(self, files: list[tuple[str, str]]) -> list[str]:
        """Errors in the ``(name, path)`` files the dataset would hold after an edit."""
        return []

    def refresh_from_files(self, files: list[tuple[str, str]]) -> None:
        """Recompute what the dataset derives from its ``(name, path)`` files."""

    def link_new_file(self, name: str) -> dict:
        """Extra columns of the Hubfile of a file added in an edit. Rows only; nothing is committed."""
        return {}

    # Hooks of the explorer, which each type of dataset may override.

    @classmethod
    def search_conditions(cls, word: str) -> list:
        """Conditions on the type's own data that match ``word`` in a free-text search."""
        return []

    @classmethod
    def explore_conditions(cls, filters: dict) -> list:
        """Conditions every result must meet, from the type's own explorer ``filters``."""
        return []

    # The same hooks for the Elasticsearch index. Each type keeps its data under its own key ("uvl", "f1").

    @classmethod
    def search_text_fields(cls) -> dict:
        """Fields of ``search_document()`` the text search reads: ``{field: (label, boost)}``."""
        return {}

    def search_document(self) -> dict:
        """The type's own data for the index."""
        return {}

    @classmethod
    def search_filters(cls, filters: dict) -> list[dict]:
        """Elasticsearch filters for the type's own explorer ``filters``, as ``explore_conditions``."""
        return []

    def files(self):
        return list(self.hubfiles)

    def get_provenance(self) -> list:
        """The provenance of the files taken from other datasets, when it was built from them."""
        return [file.provenance for file in self.files() if file.provenance is not None]

    def delete(self):
        db.session.delete(self)
        db.session.commit()

    def get_cleaned_publication_type(self):
        return self.ds_meta_data.publication_type.name.replace("_", " ").title()

    def get_zenodo_url(self):
        """Link to the dataset's record on the configured Zenodo (or fakenodo)."""
        if self.ds_meta_data.dataset_doi and self.ds_meta_data.deposition_id:
            from app.features.zenodo.services import get_zenodo_record_url

            return get_zenodo_record_url(self.ds_meta_data.deposition_id)
        return None

    def get_files_count(self):
        return len(self.files())

    def get_file_total_size(self):
        return sum(file.size for file in self.files())

    def get_file_total_size_for_human(self):
        from app.features.dataset.services import SizeService

        return SizeService().get_human_readable_size(self.get_file_total_size())

    def get_uvlhub_doi(self):
        from app.features.dataset.services import DataSetService

        return DataSetService().get_uvlhub_doi(self)

    def to_dict(self):
        return {
            "title": self.ds_meta_data.title,
            "id": self.id,
            "dataset_type": self.dataset_type,
            "dataset_type_label": self.get_dataset_type_label(),
            "created_at": self.created_at,
            "created_at_timestamp": int(self.created_at.timestamp()),
            "description": self.ds_meta_data.description,
            "authors": [author.to_dict() for author in self.ds_meta_data.authors],
            "publication_type": self.get_cleaned_publication_type(),
            "publication_doi": self.ds_meta_data.publication_doi,
            "dataset_doi": self.ds_meta_data.dataset_doi,
            "tags": self.ds_meta_data.tags.split(",") if self.ds_meta_data.tags else [],
            "url": self.get_uvlhub_doi(),
            "download": f'{request.host_url.rstrip("/")}/dataset/download/{self.id}',
            "zenodo": self.get_zenodo_url(),
            "files": [file.to_dict() for file in self.files()],
            "files_count": self.get_files_count(),
            "total_size_in_bytes": self.get_file_total_size(),
            "total_size_in_human_format": self.get_file_total_size_for_human(),
        }

    def __repr__(self):
        return f"BaseDataset<{self.id}, type={self.dataset_type}>"


class UVLDataset(BaseDataset):
    __tablename__ = "uvl_dataset"

    id = db.Column(db.Integer, db.ForeignKey("data_set.id"), primary_key=True)
    feature_models = db.relationship(
        "FeatureModel",
        backref=db.backref("data_set", lazy=True),
        lazy=True,
        cascade="all, delete-orphan",
    )

    __mapper_args__ = {
        "polymorphic_identity": "uvl",
    }

    def get_dataset_type_label(self) -> str:
        return "UVL"

    def get_zenodo_keywords(self) -> list[str]:
        return ["uvlhub"]

    def get_file_extension(self) -> str:
        return ".uvl"

    def link_new_file(self, name: str) -> dict:
        # Every UVL file belongs to a feature model.
        from app.features.featuremodel.models import FeatureModel, FMMetaData

        fm_meta_data = FMMetaData(
            uvl_filename=name, title=os.path.splitext(name)[0], description="", publication_type=PublicationType.NONE
        )
        db.session.add(fm_meta_data)
        db.session.flush()
        feature_model = FeatureModel(data_set_id=self.id, fm_meta_data_id=fm_meta_data.id)
        db.session.add(feature_model)
        db.session.flush()
        return {"feature_model_id": feature_model.id}

    @classmethod
    def search_conditions(cls, word: str) -> list:
        from app.features.featuremodel.models import FeatureModel, FMMetaData

        pattern = f"%{word}%"
        matching = (
            db.select(FeatureModel.data_set_id)
            .join(FMMetaData, FeatureModel.fm_meta_data_id == FMMetaData.id)
            .where(
                or_(
                    FMMetaData.uvl_filename.ilike(pattern),
                    FMMetaData.title.ilike(pattern),
                    FMMetaData.description.ilike(pattern),
                    FMMetaData.publication_doi.ilike(pattern),
                    FMMetaData.tags.ilike(pattern),
                )
            )
        )
        return [BaseDataset.id.in_(matching)]

    @classmethod
    def explore_conditions(cls, filters: dict) -> list:
        from app.features.featuremodel.models import FeatureModel

        # A UVL dataset without feature models is not listed.
        return [or_(BaseDataset.dataset_type != "uvl", BaseDataset.id.in_(db.select(FeatureModel.data_set_id)))]

    @classmethod
    def search_text_fields(cls) -> dict:
        return {
            "uvl.models.title": ("Feature model", 1.5),
            "uvl.models.filename": ("UVL file", 1.5),
            "uvl.models.description": ("Feature model description", 1),
            "uvl.models.tags": ("Feature model tag", 1),
        }

    def search_document(self) -> dict:
        models = [fm.fm_meta_data for fm in self.feature_models if fm.fm_meta_data]
        return {
            "uvl": {
                "models": [
                    {"title": m.title, "filename": m.uvl_filename, "description": m.description, "tags": m.tags}
                    for m in models
                ]
            }
        }

    @classmethod
    def search_filters(cls, filters: dict) -> list[dict]:
        # As in explore_conditions: a UVL dataset without feature models is not listed.
        not_uvl = {"bool": {"must_not": {"term": {"dataset_type.keyword": "uvl"}}}}
        return [{"bool": {"should": [not_uvl, {"exists": {"field": "uvl.models.filename"}}]}}]

    def files(self):
        hubfiles = getattr(self, "hubfiles", None)
        if hubfiles:
            return list(hubfiles)
        return [file for fm in self.feature_models for file in fm.files]

    def __repr__(self):
        return f"UVLDataset<{self.id}>"


# Backward-compatible alias for existing imports and tests
DataSet = UVLDataset


class FileProvenance(db.Model):
    """Where a file of a dataset built from files of other datasets was taken from.

    The title and DOI of the source dataset are copied, so the record still
    holds when the source gets a new version or is deleted.
    """

    __tablename__ = "file_provenance"

    id = db.Column(db.Integer, primary_key=True)
    file_id = db.Column(db.Integer, db.ForeignKey("file.id", ondelete="CASCADE"), nullable=False, unique=True)
    source_file_id = db.Column(db.Integer, db.ForeignKey("file.id", ondelete="SET NULL"))
    source_file_name = db.Column(db.String(120), nullable=False)
    source_dataset_id = db.Column(db.Integer, db.ForeignKey("data_set.id", ondelete="SET NULL"))
    source_dataset_title = db.Column(db.String(120), nullable=False)
    source_dataset_doi = db.Column(db.String(120), nullable=False)

    file = db.relationship(
        "Hubfile",
        foreign_keys=[file_id],
        # The database drops the provenance with its file (ondelete CASCADE).
        backref=db.backref("provenance", uselist=False, cascade="all, delete-orphan", passive_deletes=True),
    )

    def __repr__(self):
        return f"FileProvenance<file={self.file_id}, source={self.source_file_id}>"


class CartItem(db.Model):
    """A file in the cart of a logged-in user, kept between sessions."""

    __tablename__ = "cart_item"
    __table_args__ = (db.UniqueConstraint("user_id", "file_id"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    file_id = db.Column(db.Integer, db.ForeignKey("file.id", ondelete="CASCADE"), nullable=False)
    added_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"CartItem<user={self.user_id}, file={self.file_id}>"


class DSDownloadRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    dataset_id = db.Column(db.Integer, db.ForeignKey("data_set.id"))
    download_date = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    download_cookie = db.Column(db.String(36), nullable=False)

    def __repr__(self):
        return (
            f"<Download id={self.id} "
            f"dataset_id={self.dataset_id} "
            f"date={self.download_date} "
            f"cookie={self.download_cookie}>"
        )


class DSViewRecord(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    dataset_id = db.Column(db.Integer, db.ForeignKey("data_set.id"))
    view_date = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    view_cookie = db.Column(db.String(36), nullable=False)

    def __repr__(self):
        return f"<View id={self.id} dataset_id={self.dataset_id} date={self.view_date} cookie={self.view_cookie}>"


class DOIMapping(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    dataset_doi_old = db.Column(db.String(120))
    dataset_doi_new = db.Column(db.String(120))
