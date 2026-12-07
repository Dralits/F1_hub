from wtforms import FieldList, StringField
from wtforms.validators import ValidationError

from app.features.dataset.forms import BaseDatasetForm


class F1DatasetForm(BaseDatasetForm):
    """The common metadata plus the names of the CSV files already staged in the temp folder."""

    csv_files = FieldList(StringField("CSV file"))

    def validate_csv_files(self, field):
        if not self.get_csv_filenames():
            raise ValidationError("Sube al menos un archivo CSV.")

    def get_csv_filenames(self) -> list[str]:
        return [entry.data.strip() for entry in self.csv_files if entry.data and entry.data.strip()]

    def get_error_message(self) -> str:
        return " ".join(f"{field}: {messages[0]}" for field, messages in self.errors.items())
