from wtforms import FieldList, StringField
from wtforms.validators import ValidationError

from app.features.dataset.forms import BaseDatasetForm


class F1DatasetForm(BaseDatasetForm):
    """Upload form of an F1 dataset: the common metadata and its CSV files.

    The CSV files are uploaded one by one to the temp folder as they are
    dropped (and validated there); the form then carries their names in
    ``csv_files-0``, ``csv_files-1``... Unlike UVL there is no per-file
    metadata: everything an F1 file describes is computed from its content.
    """

    csv_files = FieldList(StringField("CSV file"))

    def validate_csv_files(self, field):
        if not self.get_csv_filenames():
            raise ValidationError("Sube al menos un archivo CSV.")

    def get_csv_filenames(self) -> list[str]:
        return [entry.data.strip() for entry in self.csv_files if entry.data and entry.data.strip()]

    def get_error_message(self) -> str:
        """The validation errors as one line, for the upload page."""
        return " ".join(f"{field}: {messages[0]}" for field, messages in self.errors.items())
