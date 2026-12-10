import json

from sqlalchemy import String, cast, func, or_

from app import db
from app.features.dataset.models import BaseDataset
from app.features.f1_dataset.validators import validate_dataset_files

# Explorer filters: on a value of a list column, and on a flag column.
LIST_FILTERS = {
    "f1_season": "seasons",
    "f1_circuit": "circuits",
    "f1_country": "countries",
    "f1_driver": "drivers",
    "f1_team": "teams",
}
FLAG_FILTERS = {
    "f1_rain": "has_rain",
    "f1_night": "has_night_race",
    "f1_safety_car": "has_safety_car",
    "f1_red_flag": "has_red_flag",
}
SEARCHED_COLUMNS = ("drivers", "teams", "circuits", "countries")


class F1Dataset(BaseDataset):
    """A dataset of Formula 1 Grand Prix CSV files, with the metrics computed from them."""

    __tablename__ = "f1_dataset"

    id = db.Column(db.Integer, db.ForeignKey("data_set.id", ondelete="CASCADE"), primary_key=True)

    seasons = db.Column(db.JSON, nullable=False, default=list)
    circuits = db.Column(db.JSON, nullable=False, default=list)
    countries = db.Column(db.JSON, nullable=False, default=list)
    drivers = db.Column(db.JSON, nullable=False, default=list)
    teams = db.Column(db.JSON, nullable=False, default=list)
    winners = db.Column(db.JSON, nullable=False, default=list)

    grand_prix_count = db.Column(db.Integer, nullable=False, default=0)
    total_rows = db.Column(db.Integer, nullable=False, default=0)
    total_laps = db.Column(db.Integer, nullable=False, default=0)

    has_rain = db.Column(db.Boolean, nullable=False, default=False)
    has_night_race = db.Column(db.Boolean, nullable=False, default=False)
    has_safety_car = db.Column(db.Boolean, nullable=False, default=False)
    has_red_flag = db.Column(db.Boolean, nullable=False, default=False)

    race_summaries = db.Column(db.JSON, nullable=False, default=list)

    __mapper_args__ = {
        "polymorphic_identity": "f1",
    }

    METRIC_COLUMNS = (
        "seasons",
        "circuits",
        "countries",
        "drivers",
        "teams",
        "winners",
        "grand_prix_count",
        "total_rows",
        "total_laps",
        "has_rain",
        "has_night_race",
        "has_safety_car",
        "has_red_flag",
        "race_summaries",
    )

    def get_dataset_type_label(self) -> str:
        return "F1"

    def get_zenodo_keywords(self) -> list[str]:
        return ["f1hub", "formula1"]

    def get_file_extension(self) -> str:
        return ".csv"

    def check_files(self, files: list[tuple[str, str]]) -> list[str]:
        return validate_dataset_files(files)[1]

    def refresh_from_files(self, files: list[tuple[str, str]]) -> None:
        metrics, errors = validate_dataset_files(files)
        if errors:
            raise ValueError(" ".join(errors))
        self.apply_metrics(metrics)

    @classmethod
    def search_conditions(cls, word: str) -> list:
        # The lists are stored as JSON text, so a name can be searched in it.
        pattern = f"%{word}%"
        matching = db.select(cls.id).where(
            or_(*(cast(getattr(cls, column), String).ilike(pattern) for column in SEARCHED_COLUMNS))
        )
        return [BaseDataset.id.in_(matching)]

    @classmethod
    def explore_conditions(cls, filters: dict) -> list:
        conditions = []
        for name, column in LIST_FILTERS.items():
            value = filters.get(name)
            if value in (None, "", "any"):
                continue
            if name == "f1_season":
                if not str(value).isdigit():
                    continue
                value = int(value)
            conditions.append(func.json_contains(getattr(cls, column), json.dumps(value)) == 1)
        for name, column in FLAG_FILTERS.items():
            if filters.get(name) in (True, "true", "on"):
                conditions.append(getattr(cls, column).is_(True))
        if not conditions:
            return []
        return [BaseDataset.id.in_(db.select(cls.id).where(*conditions))]

    @classmethod
    def search_text_fields(cls) -> dict:
        return {
            "f1.drivers": ("Drivers", 1.5),
            "f1.teams": ("Teams", 1.5),
            "f1.circuits": ("Circuits", 1.5),
            "f1.countries": ("Countries", 1),
        }

    def search_document(self) -> dict:
        return {"f1": {column: getattr(self, column) for column in (*LIST_FILTERS.values(), *FLAG_FILTERS.values())}}

    @classmethod
    def search_filters(cls, filters: dict) -> list[dict]:
        # The filters of explore_conditions, on the indexed columns.
        clauses = []
        for name, column in LIST_FILTERS.items():
            if filters.get(name) not in (None, "", "any"):
                field = "f1.seasons" if column == "seasons" else f"f1.{column}.keyword"
                clauses.append({"term": {field: filters[name]}})
        for name, column in FLAG_FILTERS.items():
            if filters.get(name) in (True, "true", "on"):
                clauses.append({"term": {f"f1.{column}": True}})
        return clauses

    def apply_metrics(self, metrics: dict) -> None:
        for column in self.METRIC_COLUMNS:
            setattr(self, column, metrics[column])

    def get_metrics(self) -> dict:
        return {column: getattr(self, column) for column in self.METRIC_COLUMNS}

    def to_dict(self):
        return {**super().to_dict(), "f1_metrics": self.get_metrics()}

    def __repr__(self):
        return f"F1Dataset<{self.id}>"
