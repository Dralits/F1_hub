from app import db
from app.features.dataset.models import BaseDataset
from app.features.f1_dataset.validators import validate_dataset_files


class F1Dataset(BaseDataset):
    """A dataset of Formula 1 Grand Prix CSV files.

    Its files are ``Hubfile`` rows of the base dataset; there is nothing like
    UVL's feature models. What it adds are the metrics computed from the
    files when they are uploaded (see ``metrics.aggregate_races``): lists of
    the seasons, circuits, countries, drivers, teams and winners it covers,
    counts, flags for wet, night and interrupted races, and a summary of each
    Grand Prix with its results.

    The lists are JSON arrays rather than comma-separated text because names
    such as cities can hold commas.
    """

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

    def apply_metrics(self, metrics: dict) -> None:
        """Store the metrics given by ``metrics.aggregate_races``.

        Every value is assigned anew (never mutated in place), so SQLAlchemy
        notices the change of the JSON columns.
        """
        for column in self.METRIC_COLUMNS:
            setattr(self, column, metrics[column])

    def get_metrics(self) -> dict:
        return {column: getattr(self, column) for column in self.METRIC_COLUMNS}

    def to_dict(self):
        return {**super().to_dict(), "f1_metrics": self.get_metrics()}

    def __repr__(self):
        return f"F1Dataset<{self.id}>"
