import logging
import os

from splent_framework.services.BaseService import BaseService
from werkzeug.utils import secure_filename

from app.features.dataset.repositories import AuthorRepository, DSMetaDataRepository
from app.features.dataset.services import calculate_checksum_and_size
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.repositories import F1DatasetRepository
from app.features.f1_dataset.validators import (
    ALLOWED_EXTENSION,
    has_allowed_extension,
    validate_dataset_files,
    validate_f1_csv,
)
from app.features.hubfile.repositories import HubfileRepository

logger = logging.getLogger(__name__)


class F1DatasetError(ValueError):
    """An F1 dataset cannot be created from what the user sent."""


class F1DatasetService(BaseService):
    def __init__(self):
        super().__init__(F1DatasetRepository())
        self.author_repository = AuthorRepository()
        self.dsmetadata_repository = DSMetaDataRepository()
        self.hubfile_repository = HubfileRepository()

    # ------------------------------------------------------------------
    # Files staged in the user's temp folder while the form is filled in
    # ------------------------------------------------------------------

    def save_temp_csv(self, file, current_user) -> dict:
        """Validate an uploaded F1 CSV and keep it in the user's temp folder.

        The file is checked as soon as it is dropped, so the user sees what
        is wrong with it before filling in the rest of the form. An invalid
        file is not kept. The result has ``code`` and ``message``, plus
        ``filename`` and ``grand_prix_count`` if the file is valid, or
        ``errors`` if it is not.
        """
        if not file or not file.filename:
            return {"code": 400, "message": "No se ha recibido ningún archivo."}
        filename = secure_filename(file.filename)
        if not has_allowed_extension(filename):
            return {"code": 400, "message": f"Solo se aceptan archivos {ALLOWED_EXTENSION}: {file.filename}"}

        temp_folder = current_user.temp_folder()
        os.makedirs(temp_folder, exist_ok=True)
        filename = self._free_name(temp_folder, filename)
        target = os.path.join(temp_folder, filename)
        file.save(target)

        result = validate_f1_csv(target)
        if not result.is_valid:
            os.remove(target)
            return {
                "code": 400,
                "message": f"{file.filename} no es un CSV de Fórmula 1 válido.",
                "errors": result.errors,
            }
        return {
            "code": 200,
            "message": "CSV validado correctamente.",
            "filename": filename,
            "grand_prix_count": len(result.races),
        }

    def delete_temp_file(self, filename: str, current_user) -> dict:
        """Remove a file the user staged and then took out of the form."""
        if not self._is_plain_csv_name(filename):
            return {"code": 400, "message": "Nombre de archivo no válido."}
        target = os.path.join(current_user.temp_folder(), filename)
        if not os.path.exists(target):
            return {"code": 404, "message": "El archivo no existe."}
        os.remove(target)
        return {"code": 200, "message": "Archivo eliminado."}

    @staticmethod
    def _free_name(folder: str, filename: str) -> str:
        """``filename``, or ``name (n).csv`` if the folder already has one."""
        if not os.path.exists(os.path.join(folder, filename)):
            return filename
        base, ext = os.path.splitext(filename)
        i = 1
        while os.path.exists(os.path.join(folder, f"{base} ({i}){ext}")):
            i += 1
        return f"{base} ({i}){ext}"

    @staticmethod
    def _is_plain_csv_name(filename) -> bool:
        """A bare CSV file name: no folders, so it cannot point outside the temp folder."""
        return isinstance(filename, str) and filename == os.path.basename(filename) and has_allowed_extension(filename)

    # ------------------------------------------------------------------
    # Dataset creation
    # ------------------------------------------------------------------

    def create_from_form(self, form, current_user) -> F1Dataset:
        """Create an F1 dataset from the upload form and the staged files.

        Everything is written in one transaction: metadata, authors, the
        dataset with its metrics and one hubfile per CSV. The files are
        validated again, because the dataset's metrics come from them and a
        Grand Prix must not repeat across files. Raises ``F1DatasetError``
        with a message for the user if something is wrong.
        """
        filenames = form.get_csv_filenames()
        if len(set(filenames)) != len(filenames):
            raise F1DatasetError("El mismo archivo CSV aparece más de una vez.")

        temp_folder = current_user.temp_folder()
        files = []
        for filename in filenames:
            path = os.path.join(temp_folder, filename)
            if not self._is_plain_csv_name(filename) or not os.path.isfile(path):
                raise F1DatasetError(f"El archivo {filename} no está entre los subidos. Vuelve a subirlo.")
            files.append((filename, path))

        metrics, errors = validate_dataset_files(files)
        if errors:
            raise F1DatasetError("Hay archivos CSV no válidos: " + " ".join(errors))

        main_author = {
            "name": f"{current_user.profile.surname}, {current_user.profile.name}",
            "affiliation": current_user.profile.affiliation,
            "orcid": current_user.profile.orcid,
        }
        session = self.repository.session
        try:
            dsmetadata = self.dsmetadata_repository.create(commit=False, **form.get_dsmetadata())
            for author_data in [main_author] + form.get_authors():
                author = self.author_repository.create(commit=False, ds_meta_data_id=dsmetadata.id, **author_data)
                dsmetadata.authors.append(author)

            dataset = self.repository.create(
                commit=False, user_id=current_user.id, ds_meta_data_id=dsmetadata.id, **metrics
            )
            for filename, path in files:
                checksum, size = calculate_checksum_and_size(path)
                hubfile = self.hubfile_repository.create(
                    commit=False, name=filename, checksum=checksum, size=size, data_set_id=dataset.id
                )
                dataset.hubfiles.append(hubfile)

            session.commit()
        except Exception as exc:
            logger.exception("Exception creating F1 dataset from form: %s", exc)
            session.rollback()
            raise
        return dataset
