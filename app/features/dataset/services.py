import hashlib
import logging
import os
import shutil
import tempfile
import uuid
from typing import Optional

from flask import request, session
from splent_framework.services.BaseService import BaseService
from werkzeug.utils import secure_filename

from app import db
from app.features.auth.services import AuthenticationService
from app.features.dataset.models import (
    BaseDataset,
    CartItem,
    DOIMapping,
    DSMetaData,
    DSViewRecord,
    FileProvenance,
    UVLDataset,
)
from app.features.dataset.repositories import (
    AuthorRepository,
    BaseDatasetRepository,
    DOIMappingRepository,
    DSDownloadRecordRepository,
    DSMetaDataRepository,
    DSViewRecordRepository,
    UVLDatasetRepository,
)
from app.features.featuremodel.repositories import FeatureModelRepository, FMMetaDataRepository
from app.features.hubfile.models import Hubfile, HubfileDownloadRecord, HubfileViewRecord
from app.features.hubfile.repositories import (
    HubfileDownloadRecordRepository,
    HubfileRepository,
    HubfileViewRecordRepository,
)

logger = logging.getLogger(__name__)


def calculate_checksum_and_size(file_path):
    file_size = os.path.getsize(file_path)
    with open(file_path, "rb") as file:
        content = file.read()
        hash_md5 = hashlib.md5(content).hexdigest()
        return hash_md5, file_size


class UVLDatasetService(BaseService):
    def __init__(self):
        super().__init__(UVLDatasetRepository())
        self.feature_model_repository = FeatureModelRepository()
        self.author_repository = AuthorRepository()
        self.dsmetadata_repository = DSMetaDataRepository()
        self.fmmetadata_repository = FMMetaDataRepository()
        self.hubfilerepository = HubfileRepository()

    def create_from_form(self, form, current_user) -> UVLDataset:
        main_author = {
            "name": f"{current_user.profile.surname}, {current_user.profile.name}",
            "affiliation": current_user.profile.affiliation,
            "orcid": current_user.profile.orcid,
        }
        try:
            logger.info(f"Creating dsmetadata...: {form.get_dsmetadata()}")
            dsmetadata = self.dsmetadata_repository.create(**form.get_dsmetadata())
            for author_data in [main_author] + form.get_authors():
                author = self.author_repository.create(commit=False, ds_meta_data_id=dsmetadata.id, **author_data)
                dsmetadata.authors.append(author)

            dataset = self.create(commit=False, user_id=current_user.id, ds_meta_data_id=dsmetadata.id)

            for feature_model in form.feature_models:
                uvl_filename = feature_model.uvl_filename.data
                fmmetadata = self.fmmetadata_repository.create(commit=False, **feature_model.get_fmmetadata())
                for author_data in feature_model.get_authors():
                    author = self.author_repository.create(commit=False, fm_meta_data_id=fmmetadata.id, **author_data)
                    fmmetadata.authors.append(author)

                fm = self.feature_model_repository.create(
                    commit=False, data_set_id=dataset.id, fm_meta_data_id=fmmetadata.id
                )

                file_path = os.path.join(current_user.temp_folder(), uvl_filename)
                checksum, size = calculate_checksum_and_size(file_path)

                hubfile = self.hubfilerepository.create(
                    commit=False,
                    name=uvl_filename,
                    checksum=checksum,
                    size=size,
                    data_set_id=dataset.id,
                    feature_model_id=fm.id,
                )
                fm.files.append(hubfile)
                dataset.hubfiles.append(hubfile)

            self.repository.session.commit()
        except Exception as exc:
            logger.info(f"Exception creating UVL dataset from form...: {exc}")
            self.repository.session.rollback()
            raise exc
        return dataset

    def save_temp_uvl(self, file, current_user) -> dict:
        """Persist an uploaded UVL file under the current user's temp folder."""
        if not file or not file.filename.endswith(".uvl"):
            return {"status": "error", "code": 400, "message": "No valid file"}

        temp_folder = current_user.temp_folder()
        os.makedirs(temp_folder, exist_ok=True)

        filename = file.filename
        target = os.path.join(temp_folder, filename)
        if os.path.exists(target):
            base, ext = os.path.splitext(filename)
            i = 1
            while os.path.exists(os.path.join(temp_folder, f"{base} ({i}){ext}")):
                i += 1
            filename = f"{base} ({i}){ext}"
            target = os.path.join(temp_folder, filename)

        try:
            file.save(target)
        except Exception as exc:
            return {"status": "error", "code": 500, "message": str(exc)}

        return {
            "status": "ok",
            "code": 200,
            "message": "UVL uploaded and validated successfully",
            "filename": filename,
        }

    def delete_temp_file(self, filename: str, current_user) -> dict:
        """Remove a previously-uploaded UVL from the user's temp folder."""
        if not filename:
            return {"status": "error", "code": 400, "error": "Error: filename missing"}
        target = os.path.join(current_user.temp_folder(), filename)
        if not os.path.exists(target):
            return {"status": "error", "code": 404, "error": "Error: File not found"}
        os.remove(target)
        return {"status": "ok", "code": 200, "message": "File deleted successfully"}


class DataSetService(BaseService):
    def __init__(self):
        super().__init__(BaseDatasetRepository())
        self.uvl_dataset_service = UVLDatasetService()
        self.feature_model_repository = FeatureModelRepository()
        self.author_repository = AuthorRepository()
        self.dsmetadata_repository = DSMetaDataRepository()
        self.fmmetadata_repository = FMMetaDataRepository()
        self.dsdownloadrecord_repository = DSDownloadRecordRepository()
        self.hubfiledownloadrecord_repository = HubfileDownloadRecordRepository()
        self.hubfilerepository = HubfileRepository()
        self.dsviewrecord_repostory = DSViewRecordRepository()
        self.hubfileviewrecord_repository = HubfileViewRecordRepository()

    def move_files(self, dataset: BaseDataset):
        current_user = AuthenticationService().get_authenticated_user()
        source_dir = current_user.temp_folder()

        working_dir = os.getenv("WORKING_DIR", "")
        dest_dir = os.path.join(working_dir, "uploads", f"user_{current_user.id}", f"dataset_{dataset.id}")

        os.makedirs(dest_dir, exist_ok=True)

        for hubfile in dataset.files():
            shutil.move(os.path.join(source_dir, hubfile.name), dest_dir)

    def move_feature_models(self, dataset: BaseDataset):
        self.move_files(dataset)

    def get_synchronized(self, current_user_id: int) -> list[BaseDataset]:
        return self.repository.get_synchronized(current_user_id)

    def get_unsynchronized(self, current_user_id: int) -> list[BaseDataset]:
        return self.repository.get_unsynchronized(current_user_id)

    def get_unsynchronized_dataset(self, current_user_id: int, dataset_id: int) -> Optional[BaseDataset]:
        return self.repository.get_unsynchronized_dataset(current_user_id, dataset_id)

    def latest_synchronized(self):
        return self.repository.latest_synchronized()

    def count_synchronized_datasets(self):
        return self.repository.count_synchronized_datasets()

    def count_authors(self) -> int:
        return self.author_repository.count()

    def count_dsmetadata(self) -> int:
        return self.dsmetadata_repository.count()

    def total_dataset_downloads(self) -> int:
        return self.dsdownloadrecord_repository.total_dataset_downloads()

    def total_dataset_views(self) -> int:
        return self.dsviewrecord_repostory.total_dataset_views()

    def create_from_form(self, form, current_user) -> BaseDataset:
        return self.uvl_dataset_service.create_from_form(form=form, current_user=current_user)

    def update_dsmetadata(self, id, **kwargs):
        return self.dsmetadata_repository.update(id, **kwargs)

    def save_temp_uvl(self, file, current_user) -> dict:
        return self.uvl_dataset_service.save_temp_uvl(file=file, current_user=current_user)

    def delete_temp_file(self, filename: str, current_user) -> dict:
        return self.uvl_dataset_service.delete_temp_file(filename=filename, current_user=current_user)

    def upload_dataset(self, form, current_user, creator_fn=None) -> dict:
        """End-to-end polymorphic dataset upload: persist locally, push to Zenodo, clean up."""
        create_fn = creator_fn or self.create_from_form
        try:
            dataset = create_fn(form=form, current_user=current_user)
            logger.info("Created dataset: %s", dataset)
            self.move_files(dataset)
        except Exception as exc:
            logger.exception("Exception while creating dataset locally: %s", exc)
            return {"status": "error", "code": 400, "message": str(exc)}

        from app.features.zenodo.services import ZenodoService

        zenodo = ZenodoService()
        zenodo_data = {}
        try:
            zenodo_data = zenodo.create_new_deposition(dataset) or {}
        except Exception as exc:
            logger.exception("Exception while creating deposition in Zenodo: %s", exc)

        if zenodo_data.get("conceptrecid"):
            deposition_id = zenodo_data.get("id")
            self.update_dsmetadata(dataset.ds_meta_data_id, deposition_id=deposition_id)
            try:
                for hubfile in dataset.files():
                    zenodo.upload_file(dataset, deposition_id, hubfile)
                zenodo.publish_deposition(deposition_id)
                deposition_doi = zenodo.get_doi(deposition_id)
                self.update_dsmetadata(dataset.ds_meta_data_id, dataset_doi=deposition_doi)
            except Exception as exc:
                msg = f"could not upload files to Zenodo and update DOI: {exc}"
                return {"status": "partial", "code": 200, "message": msg}

        temp_path = current_user.temp_folder()
        if os.path.isdir(temp_path):
            shutil.rmtree(temp_path)

        return {"status": "ok", "code": 200, "message": "Everything works!"}

    def build_from_files(self, form, current_user, files: list[Hubfile]) -> dict:
        """Create and publish a dataset from ``files`` of published datasets, as an upload is.

        The result is the one of ``upload_dataset`` plus, once created, the ``dataset``.
        """
        created = {}

        def create(form, current_user):
            created["dataset"] = self._create_from_files(form, current_user, files)
            return created["dataset"]

        result = self.upload_dataset(form=form, current_user=current_user, creator_fn=create)
        if "dataset" in created:
            result["dataset"] = created["dataset"]
        return result

    def _create_from_files(self, form, current_user, files: list[Hubfile]) -> BaseDataset:
        """Copy ``files`` to the user's temp folder and create the dataset, its files and their provenance.

        The dataset is of the type of the files, which must all be of one type,
        and it checks them as an upload of that type would. Raises ValueError
        for the user.
        """
        if not files:
            raise ValueError("Your cart is empty.")
        if any(not self.is_published(file.data_set) for file in files):
            raise ValueError("Some files of your cart no longer belong to a published dataset.")
        types = {file.data_set.dataset_type for file in files}
        if len(types) != 1:
            raise ValueError(
                "A dataset holds files of one type only: keep the files of one type in your cart to create it."
            )
        dataset = BaseDataset.__mapper__.polymorphic_map[types.pop()].class_(user_id=current_user.id)

        temp_folder = current_user.temp_folder()
        os.makedirs(temp_folder, exist_ok=True)
        paths = []
        for name, file in zip(self._unique_names(files), files):
            path = os.path.join(temp_folder, name)
            shutil.copy(file.get_path(), path)
            paths.append((name, path))

        db_session = self.repository.session
        try:
            errors = dataset.check_files(paths)
            if errors:
                raise ValueError(" ".join(errors))

            dsmetadata = self.dsmetadata_repository.create(commit=False, **form.get_dsmetadata())
            self.author_repository.create(
                commit=False,
                ds_meta_data_id=dsmetadata.id,
                name=f"{current_user.profile.surname}, {current_user.profile.name}",
                affiliation=current_user.profile.affiliation,
                orcid=current_user.profile.orcid,
            )
            dataset.ds_meta_data_id = dsmetadata.id
            dataset.refresh_from_files(paths)
            db_session.add(dataset)
            db_session.flush()

            for (name, path), source in zip(paths, files):
                checksum, size = calculate_checksum_and_size(path)
                hubfile = self.hubfilerepository.create(
                    commit=False,
                    name=name,
                    checksum=checksum,
                    size=size,
                    data_set_id=dataset.id,
                    **dataset.link_new_file(name),
                )
                db_session.add(
                    FileProvenance(
                        file_id=hubfile.id,
                        source_file_id=source.id,
                        source_file_name=source.name,
                        source_dataset_id=source.data_set.id,
                        source_dataset_title=source.data_set.ds_meta_data.title,
                        source_dataset_doi=source.data_set.ds_meta_data.dataset_doi,
                    )
                )
            db_session.commit()
        except Exception:
            db_session.rollback()
            for _name, path in paths:
                if os.path.exists(path):
                    os.remove(path)
            raise
        return dataset

    @staticmethod
    def _unique_names(files: list[Hubfile]) -> list[str]:
        """The names of ``files`` in the new dataset: ``name (n).ext`` for one already taken."""
        names, taken = [], set()
        for file in files:
            base, ext = os.path.splitext(file.name)
            name, i = file.name, 1
            while name in taken:
                name = f"{base} ({i}){ext}"
                i += 1
            taken.add(name)
            names.append(name)
        return names

    @staticmethod
    def dataset_folder(dataset: BaseDataset) -> str:
        working_dir = os.getenv("WORKING_DIR", "")
        return os.path.join(working_dir, "uploads", f"user_{dataset.user_id}", f"dataset_{dataset.id}")

    @staticmethod
    def is_published(dataset: BaseDataset) -> bool:
        return bool(dataset.ds_meta_data.deposition_id and dataset.ds_meta_data.dataset_doi)

    def edit_dataset(self, dataset: BaseDataset, metadata: dict, new_files=(), remove_file_ids=()) -> dict:
        """Apply an edit of a published dataset, locally and on Zenodo.

        * Only metadata changed: the deposition is updated in place and keeps
          its DOI.
        * The files changed (some removed, some added): a new version is
          published, with a new DOI under the same concept DOI. The dataset
          moves to it, and the old DOI is mapped to the new one so its links
          keep working.

        Zenodo goes first. If it fails nothing changes locally. ``metadata``
        holds the ``DSMetaData`` columns to set; ``new_files`` are uploaded
        ``FileStorage`` objects; ``remove_file_ids`` are ids of the dataset's
        hubfiles. The result has ``status``, ``code``, ``message`` and, on
        success, ``doi``.
        """
        from app.features.zenodo.services import ZenodoService

        if not self.is_published(dataset):
            return {"status": "error", "code": 400, "message": "Only datasets published on Zenodo can be edited."}

        current = {hubfile.id: hubfile for hubfile in dataset.files()}
        remove_ids = set(remove_file_ids)
        if remove_ids - current.keys():
            return {"status": "error", "code": 400, "message": "Some of the files to remove are not in this dataset."}
        removed = [hubfile for hubfile_id, hubfile in current.items() if hubfile_id in remove_ids]
        kept = [hubfile for hubfile_id, hubfile in current.items() if hubfile_id not in remove_ids]

        staging_dir = tempfile.mkdtemp()
        try:
            added, error = self._stage_new_files(
                new_files,
                staging_dir,
                taken={hubfile.name for hubfile in kept},
                extension=dataset.get_file_extension(),
                label=dataset.get_dataset_type_label(),
            )
            if error:
                return {"status": "error", "code": 400, "message": error}
            if not kept and not added:
                return {"status": "error", "code": 400, "message": "A dataset needs at least one file."}

            before = sorted((hubfile.name, hubfile.checksum) for hubfile in current.values())
            after = sorted(
                [(hubfile.name, hubfile.checksum) for hubfile in kept] + [(f["name"], f["checksum"]) for f in added]
            )
            files_changed = before != after

            folder = self.dataset_folder(dataset)
            paths = [(hubfile.name, os.path.join(folder, hubfile.name)) for hubfile in kept]
            paths += [(f["name"], f["path"]) for f in added]
            if files_changed:
                errors = dataset.check_files(paths)
                if errors:
                    return {"status": "error", "code": 400, "message": " ".join(errors)}

            meta = dataset.ds_meta_data
            metadata_changed = any((getattr(meta, key) or None) != (value or None) for key, value in metadata.items())
            if not files_changed and not metadata_changed:
                return {"status": "ok", "code": 200, "message": "Nothing to update.", "doi": meta.dataset_doi}

            for key, value in metadata.items():
                setattr(meta, key, value)

            zenodo = ZenodoService()
            try:
                if files_changed:
                    published = zenodo.publish_new_version_from_paths(dataset, meta.deposition_id, paths)
                else:
                    zenodo.update_metadata(meta.deposition_id, dataset)
            except Exception as exc:
                logger.exception("Zenodo rejected the edit of dataset %s: %s", dataset.id, exc)
                self.repository.session.rollback()
                return {"status": "error", "code": 502, "message": f"Zenodo did not accept the changes: {exc}"}

            if files_changed:
                self._replace_files(dataset, removed, added)
                dataset.refresh_from_files(paths)
                old_doi = meta.dataset_doi
                meta.deposition_id = published["id"]
                meta.dataset_doi = published["doi"]
                self.repository.session.add(DOIMapping(dataset_doi_old=old_doi, dataset_doi_new=published["doi"]))
            self.repository.session.commit()

            if files_changed:
                self._move_files_on_disk(dataset, removed, added)
                message = f"New version published with DOI {meta.dataset_doi}."
            else:
                message = "Metadata updated. The DOI does not change."
            return {"status": "ok", "code": 200, "message": message, "doi": meta.dataset_doi}
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

    @staticmethod
    def _stage_new_files(
        new_files, staging_dir: str, taken: set, extension: str = ".uvl", label: str = "UVL"
    ) -> tuple[list[dict], Optional[str]]:
        """Save the uploads in ``staging_dir``. Returns them, or an error message."""
        added = []
        taken = set(taken)
        for upload in new_files:
            name = secure_filename(upload.filename or "")
            if not name.lower().endswith(extension):
                return [], f"{upload.filename} is not a {label} file."
            if name in taken:
                return [], f"The dataset already has a file named {name}. Remove it to replace it."
            path = os.path.join(staging_dir, name)
            upload.save(path)
            checksum, size = calculate_checksum_and_size(path)
            added.append({"name": name, "path": path, "checksum": checksum, "size": size})
            taken.add(name)
        return added, None

    def _replace_files(self, dataset: BaseDataset, removed, added) -> None:
        """Drop the removed hubfiles and create the added ones (rows only; nothing is committed)."""
        session = self.repository.session
        for hubfile in removed:
            # Their view and download records point at the file row.
            HubfileViewRecord.query.filter_by(file_id=hubfile.id).delete()
            HubfileDownloadRecord.query.filter_by(file_id=hubfile.id).delete()
            feature_model = hubfile.feature_model
            if hubfile in dataset.hubfiles:
                dataset.hubfiles.remove(hubfile)
            session.delete(hubfile)
            if feature_model is not None:
                session.delete(feature_model)

        for file in added:
            hubfile = self.hubfilerepository.create(
                commit=False,
                name=file["name"],
                checksum=file["checksum"],
                size=file["size"],
                data_set_id=dataset.id,
                **dataset.link_new_file(file["name"]),
            )
            dataset.hubfiles.append(hubfile)

    def _move_files_on_disk(self, dataset: BaseDataset, removed, added) -> None:
        folder = self.dataset_folder(dataset)
        os.makedirs(folder, exist_ok=True)
        for hubfile in removed:
            path = os.path.join(folder, hubfile.name)
            if os.path.exists(path):
                os.remove(path)
        for file in added:
            shutil.move(file["path"], os.path.join(folder, file["name"]))

    def build_download_archive(self, dataset: BaseDataset) -> tuple[str, str]:
        """Zip the dataset's uploaded files and return ``(tmp_dir, zip_name)``."""
        source_dir = self.dataset_folder(dataset)
        zip_name = f"dataset_{dataset.id}.zip"
        entries = []
        for subdir, _dirs, files in os.walk(source_dir):
            for filename in files:
                full_path = os.path.join(subdir, filename)
                relative_path = os.path.relpath(full_path, source_dir)
                entries.append((os.path.join(zip_name[:-4], relative_path), full_path))
        return self.write_archive(zip_name, entries)

    @staticmethod
    def write_archive(zip_name: str, entries: list[tuple[str, str]]) -> tuple[str, str]:
        """Write the ``(arcname, path)`` entries to ``zip_name`` in a new temp dir; returns ``(tmp_dir, zip_name)``."""
        from zipfile import ZipFile

        tmp_dir = tempfile.mkdtemp()
        with ZipFile(os.path.join(tmp_dir, zip_name), "w") as zipf:
            for arcname, path in entries:
                zipf.write(path, arcname=arcname)
        return tmp_dir, zip_name

    def get_uvlhub_doi(self, dataset: BaseDataset) -> str:
        domain = os.getenv("DOMAIN", "localhost")
        return f"http://{domain}/doi/{dataset.ds_meta_data.dataset_doi}"


class AuthorService(BaseService):
    def __init__(self):
        super().__init__(AuthorRepository())


class DSDownloadRecordService(BaseService):
    def __init__(self):
        super().__init__(DSDownloadRecordRepository())

    def record_download(self, user, dataset_id: int, cookie: str) -> None:
        """Record a download once per (user/anonymous, dataset, cookie) tuple."""
        from datetime import datetime, timezone

        user_id = user.id if user.is_authenticated else None
        if self.repository.find_by_user_dataset_cookie(user_id, dataset_id, cookie):
            return
        self.create(
            user_id=user_id,
            dataset_id=dataset_id,
            download_date=datetime.now(timezone.utc),
            download_cookie=cookie,
        )


class DSMetaDataService(BaseService):
    def __init__(self):
        super().__init__(DSMetaDataRepository())

    def update(self, id, **kwargs):
        return self.repository.update(id, **kwargs)

    def filter_by_doi(self, doi: str) -> Optional[DSMetaData]:
        return self.repository.filter_by_doi(doi)


class DSViewRecordService(BaseService):
    def __init__(self):
        super().__init__(DSViewRecordRepository())

    def the_record_exists(self, dataset: BaseDataset, user_cookie: str):
        return self.repository.the_record_exists(dataset, user_cookie)

    def create_new_record(self, dataset: BaseDataset, user_cookie: str) -> DSViewRecord:
        return self.repository.create_new_record(dataset, user_cookie)

    def create_cookie(self, dataset: BaseDataset) -> str:
        user_cookie = request.cookies.get("view_cookie")
        if not user_cookie:
            user_cookie = str(uuid.uuid4())

        existing_record = self.the_record_exists(dataset=dataset, user_cookie=user_cookie)

        if not existing_record:
            self.create_new_record(dataset=dataset, user_cookie=user_cookie)

        return user_cookie


class DOIMappingService(BaseService):
    def __init__(self):
        super().__init__(DOIMappingRepository())

    def get_new_doi(self, old_doi: str) -> str:
        doi_mapping = self.repository.get_new_doi(old_doi)
        if doi_mapping:
            return doi_mapping.dataset_doi_new
        else:
            return None


class CartService:
    """The cart: files of published datasets, picked anywhere on the hub, to download together or to
    build a dataset of one's own from.

    An anonymous visitor's cart lives in the session. A logged-in user's cart is
    stored, so it is kept between sessions, and the anonymous cart joins it on
    login. Files of any type may be mixed; building a dataset checks the type.
    """

    SESSION_KEY = "cart"

    def get_file_ids(self, user) -> list[int]:
        if user.is_authenticated:
            items = CartItem.query.filter_by(user_id=user.id).order_by(CartItem.id).all()
            return [item.file_id for item in items]
        return list(session.get(self.SESSION_KEY, []))

    def get_files(self, user) -> list[Hubfile]:
        """The files in the cart that still exist, in the order they were added."""
        ids = self.get_file_ids(user)
        files = {file.id: file for file in Hubfile.query.filter(Hubfile.id.in_(ids)).all()} if ids else {}
        return [files[file_id] for file_id in ids if file_id in files]

    def count(self, user) -> int:
        return len(self.get_files(user))

    def add(self, user, file_ids: list[int]) -> dict:
        """Add files of published datasets. The result has ``status``, ``code``, ``message`` and ``count``."""
        files = Hubfile.query.filter(Hubfile.id.in_(file_ids)).all() if file_ids else []
        if not files or len(files) != len(set(file_ids)):
            return self._result(user, "error", 400, "Choose files that exist.")
        if any(not DataSetService.is_published(file.data_set) for file in files):
            return self._result(user, "error", 400, "Only files of published datasets can be added to the cart.")

        ids = self.get_file_ids(user)
        new = [file.id for file in files if file.id not in ids]
        self._store(user, new)
        return self._result(user, "ok", 200, f"{len(new)} file(s) added to your cart.")

    def add_dataset(self, user, dataset: BaseDataset) -> dict:
        """Add every file of a published dataset."""
        return self.add(user, [file.id for file in dataset.files()])

    def remove(self, user, file_id: int) -> None:
        if user.is_authenticated:
            CartItem.query.filter_by(user_id=user.id, file_id=file_id).delete()
            db.session.commit()
        else:
            session[self.SESSION_KEY] = [selected for selected in self.get_file_ids(user) if selected != file_id]

    def clear(self, user) -> None:
        if user.is_authenticated:
            CartItem.query.filter_by(user_id=user.id).delete()
            db.session.commit()
        else:
            session.pop(self.SESSION_KEY, None)

    def merge_session_cart(self, user) -> None:
        """Move the anonymous cart of this session into the stored cart of ``user``, who just logged in."""
        anonymous = session.pop(self.SESSION_KEY, [])
        if not anonymous:
            return
        stored = set(self.get_file_ids(user))
        existing = {file.id for file in Hubfile.query.filter(Hubfile.id.in_(anonymous)).all()}
        self._store(user, [file_id for file_id in anonymous if file_id in existing and file_id not in stored])

    def _store(self, user, new_ids: list[int]) -> None:
        if user.is_authenticated:
            for file_id in new_ids:
                db.session.add(CartItem(user_id=user.id, file_id=file_id))
            db.session.commit()
        else:
            session[self.SESSION_KEY] = self.get_file_ids(user) + new_ids

    def _result(self, user, status: str, code: int, message: str) -> dict:
        return {"status": status, "code": code, "message": message, "count": self.count(user)}

    def build_archive(self, files: list[Hubfile]) -> tuple[str, str]:
        """Zip ``files`` with one folder per source dataset and return ``(tmp_dir, zip_name)``."""
        entries = []
        for file in files:
            dataset = file.data_set
            folder = f"{secure_filename(dataset.ds_meta_data.title) or 'dataset'}_{dataset.id}"
            entries.append((os.path.join(folder, file.name), file.get_path()))
        return DataSetService.write_archive("cart.zip", entries)


class SizeService:
    def __init__(self):
        pass

    def get_human_readable_size(self, size: int) -> str:
        if size < 1024:
            return f"{size} bytes"
        elif size < 1024**2:
            return f"{round(size / 1024, 2)} KB"
        elif size < 1024**3:
            return f"{round(size / (1024 ** 2), 2)} MB"
        else:
            return f"{round(size / (1024 ** 3), 2)} GB"
