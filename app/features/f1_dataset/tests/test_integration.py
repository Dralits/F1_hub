"""HTTP integration tests for the f1_dataset feature.

Drive the application through the Flask test client. The ``test_client``
fixture from splent_framework rebuilds a clean DB per test for full isolation.

They cover the upload page, the staging of CSV files (validated as they are
dropped) and the whole upload: an F1Dataset with its metrics, its files in
the dataset folder, and published on fakenodo.
"""

import io

import pytest

from app.features.dataset.models import BaseDataset
from app.features.dataset.repositories import BaseDatasetRepository
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.tests.conftest import data_file, signup, stage

pytestmark = pytest.mark.integration

ITALIA = "gp_italia_2024.csv"
SINGAPUR = "gp_singapur_2024.csv"


def _form(**overrides):
    form = {
        "title": "Gira europea y asiática 2024",
        "desc": "Resultados de Monza y Singapur",
        "publication_type": "none",
        "tags": "f1, 2024",
    }
    form.update(overrides)
    return form


def _only_dataset_of(user_id) -> BaseDataset:
    """The user's single dataset, of whatever type, read afresh from the database."""
    session = BaseDatasetRepository().session
    session.expire_all()
    return session.query(BaseDataset).filter_by(user_id=user_id).one()


def _dataset_count() -> int:
    """Datasets of every type (DataSetRepository counts only UVL ones)."""
    return BaseDatasetRepository().count()


# --------------------------------------------------------------------------
# Upload page
# --------------------------------------------------------------------------


def test_upload_page_redirects_anonymous_visitors_to_login(test_client):
    response = test_client.get("/f1_dataset/upload", follow_redirects=False)

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_upload_page_renders_for_a_logged_in_user(test_client):
    signup(test_client)

    response = test_client.get("/f1_dataset/upload")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<b>Upload</b> F1 dataset" in body
    assert 'id="f1Dropzone"' in body
    assert 'data-upload-url="/f1_dataset/upload"' in body
    assert "I agree to have my dataset files automatically uploaded" in body
    # The columns the validator expects are listed on the page.
    assert "nombre_gran_premio" in body
    assert "posicion_final" in body
    assert "adelantamientos" in body


def test_sidebar_offers_an_upload_page_per_dataset_type(test_client):
    signup(test_client)

    body = test_client.get("/f1_dataset/upload").get_data(as_text=True)

    assert 'href="/dataset/upload"' in body
    assert "Upload UVL dataset" in body
    assert 'href="/f1_dataset/upload"' in body
    assert "Upload F1 dataset" in body


def test_uvl_upload_page_still_posts_to_its_own_route(test_client):
    signup(test_client)

    body = test_client.get("/dataset/upload").get_data(as_text=True)

    assert 'data-upload-url="/dataset/upload"' in body
    assert "I agree to have my feature models automatically uploaded" in body
    assert 'id="myDropzone"' in body


# --------------------------------------------------------------------------
# Staging files
# --------------------------------------------------------------------------


def test_a_valid_csv_is_validated_and_staged(test_client, uploads):
    user_id = signup(test_client)

    response = stage(test_client, ITALIA, data_file(ITALIA))

    assert response.status_code == 200
    assert response.get_json() == {
        "message": "CSV validado correctamente.",
        "filename": ITALIA,
        "grand_prix_count": 1,
    }
    assert (uploads / "temp" / str(user_id) / ITALIA).read_bytes() == data_file(ITALIA)


def test_staging_the_same_name_twice_keeps_both(test_client, uploads):
    signup(test_client)

    stage(test_client, ITALIA, data_file(ITALIA))
    response = stage(test_client, ITALIA, data_file(ITALIA))

    assert response.get_json()["filename"] == "gp_italia_2024 (1).csv"


def test_an_invalid_csv_is_rejected_with_its_errors_and_not_kept(test_client, uploads):
    user_id = signup(test_client)

    response = stage(test_client, "invalid_gp.csv", data_file("invalid_gp.csv"))

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["message"] == "invalid_gp.csv no es un CSV de Fórmula 1 válido."
    assert "Línea 2, columna num_vueltas: debe ser un entero mayor o igual que 1, no -53." in payload["errors"]
    assert "Línea 2, columna lluvia: debe ser un valor lógico (true/false), no 'quizás'." in payload["errors"]
    assert not (uploads / "temp" / str(user_id) / "invalid_gp.csv").exists()


def test_a_file_that_is_not_csv_is_rejected(test_client, uploads):
    signup(test_client)

    response = stage(test_client, "model.uvl", b"features\n    Car\n")

    assert response.status_code == 400
    assert response.get_json()["message"] == "Solo se aceptan archivos .csv: model.uvl"


def test_staging_requires_login(test_client):
    response = stage(test_client, ITALIA, data_file(ITALIA))

    assert response.status_code == 302


def test_a_staged_file_can_be_deleted(test_client, uploads):
    user_id = signup(test_client)
    stage(test_client, ITALIA, data_file(ITALIA))

    response = test_client.post("/f1_dataset/file/delete", json={"file": ITALIA})

    assert response.status_code == 200
    assert not (uploads / "temp" / str(user_id) / ITALIA).exists()


@pytest.mark.parametrize("name", ["../secret.csv", "..", "nested/gp.csv", "", None, "gp.txt"])
def test_deleting_only_takes_plain_csv_names(test_client, uploads, name):
    signup(test_client)

    response = test_client.post("/f1_dataset/file/delete", json={"file": name})

    assert response.status_code == 400


def test_deleting_a_file_that_is_not_staged(test_client, uploads):
    signup(test_client)

    response = test_client.post("/f1_dataset/file/delete", json={"file": "missing.csv"})

    assert response.status_code == 404


# --------------------------------------------------------------------------
# Whole upload
# --------------------------------------------------------------------------


def test_upload_creates_an_f1_dataset_with_its_metrics_and_publishes_it(test_client, uploads, fakenodo):
    user_id = signup(test_client)
    stage(test_client, ITALIA, data_file(ITALIA))
    stage(test_client, SINGAPUR, data_file(SINGAPUR))

    response = test_client.post(
        "/f1_dataset/upload", data=_form(**{"csv_files-0": ITALIA, "csv_files-1": SINGAPUR})
    )

    assert response.status_code == 200, response.get_json()
    with test_client.application.app_context():
        dataset = _only_dataset_of(user_id)

        # Loaded through the base class, it comes back as an F1 dataset.
        assert isinstance(dataset, F1Dataset)
        assert dataset.dataset_type == "f1"
        assert dataset.get_dataset_type_label() == "F1"

        assert dataset.grand_prix_count == 2
        assert dataset.total_rows == 9
        assert dataset.total_laps == 53 + 62
        assert dataset.seasons == [2024]
        assert dataset.circuits == ["Autodromo Nazionale Monza", "Marina Bay Street Circuit"]
        assert dataset.countries == ["Italia", "Singapur"]
        assert dataset.winners == ["Charles Leclerc", "Lando Norris"]
        assert "Fernando Alonso" in dataset.drivers  # retired, still a driver of the dataset
        assert dataset.teams == ["Aston Martin", "Ferrari", "McLaren", "Red Bull", "Williams"]
        assert dataset.has_rain is True
        assert dataset.has_night_race is True
        assert dataset.has_safety_car is True
        assert dataset.has_red_flag is True
        assert [race["grand_prix"] for race in dataset.race_summaries] == [
            "Gran Premio de Italia",
            "Gran Premio de Singapur",
        ]

        meta = dataset.ds_meta_data
        assert meta.title == "Gira europea y asiática 2024"
        assert meta.authors[0].name == "Alonso, Fernando"

        assert sorted(hubfile.name for hubfile in dataset.files()) == [ITALIA, SINGAPUR]
        folder = uploads / f"user_{user_id}" / f"dataset_{dataset.id}"
        assert (folder / ITALIA).read_bytes() == data_file(ITALIA)
        assert (folder / SINGAPUR).read_bytes() == data_file(SINGAPUR)
        assert not (uploads / "temp" / str(user_id)).exists()

        # Published on fakenodo: it has a deposition and a DOI.
        deposition_id = meta.deposition_id
        assert deposition_id is not None
        assert meta.dataset_doi

    deposition = fakenodo.get(f"/fakenodo/api/deposit/depositions/{deposition_id}").get_json()
    assert sorted(file["filename"] for file in deposition["files"]) == [ITALIA, SINGAPUR]
    assert "formula1" in deposition["metadata"]["keywords"]


def test_upload_without_files_is_rejected(test_client, uploads):
    signup(test_client)

    response = test_client.post("/f1_dataset/upload", data=_form())

    assert response.status_code == 400
    assert response.get_json()["message"] == "csv_files: Sube al menos un archivo CSV."


def test_upload_without_title_is_rejected(test_client, uploads):
    signup(test_client)
    stage(test_client, ITALIA, data_file(ITALIA))

    response = test_client.post("/f1_dataset/upload", data=_form(title="", **{"csv_files-0": ITALIA}))

    assert response.status_code == 400
    assert response.get_json()["message"] == "title: This field is required."


def test_upload_with_a_file_that_was_not_staged_is_rejected(test_client, uploads):
    signup(test_client)

    response = test_client.post("/f1_dataset/upload", data=_form(**{"csv_files-0": "missing.csv"}))

    assert response.status_code == 400
    assert response.get_json()["message"] == "El archivo missing.csv no está entre los subidos. Vuelve a subirlo."
    with test_client.application.app_context():
        assert _dataset_count() == 0


def test_upload_rejects_a_grand_prix_repeated_across_files(test_client, uploads):
    signup(test_client)
    stage(test_client, ITALIA, data_file(ITALIA))
    stage(test_client, "copia.csv", data_file(ITALIA))

    response = test_client.post(
        "/f1_dataset/upload", data=_form(**{"csv_files-0": ITALIA, "csv_files-1": "copia.csv"})
    )

    assert response.status_code == 400
    assert response.get_json()["message"] == (
        "Hay archivos CSV no válidos: copia.csv: el Gran Premio 'Gran Premio de Italia' (2024) "
        f"ya está en {ITALIA}."
    )
    with test_client.application.app_context():
        assert _dataset_count() == 0


# --------------------------------------------------------------------------
# Edit (the edit page shared by every dataset type)
# --------------------------------------------------------------------------


def _upload(test_client, *names) -> dict:
    """Upload and publish an F1 dataset with the given data files.

    Returns what the tests need of it, read inside an app context: its id,
    owner, DOI and file ids by name.
    """
    user_id = signup(test_client)
    for name in names:
        stage(test_client, name, data_file(name))
    files = {f"csv_files-{i}": name for i, name in enumerate(names)}
    assert test_client.post("/f1_dataset/upload", data=_form(**files)).status_code == 200
    with test_client.application.app_context():
        dataset = _only_dataset_of(user_id)
        return {
            "id": dataset.id,
            "user_id": user_id,
            "doi": dataset.ds_meta_data.dataset_doi,
            "files": {hubfile.name: hubfile.id for hubfile in dataset.files()},
        }


def _edit(test_client, dataset_id, **data):
    form = _form(publication_doi="")
    form.update(data)
    return test_client.post(f"/dataset/{dataset_id}/edit", data=form, content_type="multipart/form-data")


def test_edit_page_works_for_an_f1_dataset(test_client, uploads, fakenodo):
    uploaded = _upload(test_client, ITALIA)

    response = test_client.get(f"/dataset/{uploaded['id']}/edit")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "F1 files" in body
    assert "Add F1 files" in body
    assert 'accept=".csv"' in body
    assert ITALIA in body


def test_editing_only_metadata_keeps_the_doi_and_the_metrics(test_client, uploads, fakenodo):
    uploaded = _upload(test_client, ITALIA)

    response = _edit(test_client, uploaded["id"], title="Monza 2024")

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _only_dataset_of(uploaded["user_id"])
        assert dataset.ds_meta_data.title == "Monza 2024"
        assert dataset.ds_meta_data.dataset_doi == uploaded["doi"]
        assert dataset.grand_prix_count == 1


def test_adding_a_csv_publishes_a_new_version_and_refreshes_the_metrics(test_client, uploads, fakenodo):
    uploaded = _upload(test_client, ITALIA)

    response = _edit(test_client, uploaded["id"], new_files=[(io.BytesIO(data_file(SINGAPUR)), SINGAPUR)])

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _only_dataset_of(uploaded["user_id"])
        assert dataset.ds_meta_data.dataset_doi != uploaded["doi"]
        assert sorted(hubfile.name for hubfile in dataset.files()) == [ITALIA, SINGAPUR]
        assert dataset.grand_prix_count == 2
        assert dataset.total_rows == 9
        assert dataset.has_rain is True
        assert dataset.winners == ["Charles Leclerc", "Lando Norris"]


def test_removing_a_csv_recomputes_the_metrics(test_client, uploads, fakenodo):
    uploaded = _upload(test_client, ITALIA, SINGAPUR)

    response = _edit(test_client, uploaded["id"], remove_files=[str(uploaded["files"][SINGAPUR])])

    assert response.status_code == 302
    with test_client.application.app_context():
        dataset = _only_dataset_of(uploaded["user_id"])
        assert [hubfile.name for hubfile in dataset.files()] == [ITALIA]
        assert dataset.grand_prix_count == 1
        assert dataset.countries == ["Italia"]
        assert dataset.has_rain is False
        assert dataset.has_night_race is False


@pytest.mark.parametrize(
    "name, content, message",
    [
        ("invalid_gp.csv", data_file("invalid_gp.csv"), "invalid_gp.csv: Línea 2, columna num_vueltas"),
        ("copia.csv", data_file(ITALIA), "(2024) ya está en"),
        ("notes.txt", b"x", "notes.txt is not a F1 file."),
    ],
)
def test_invalid_files_are_rejected_on_edit_and_nothing_changes(test_client, uploads, fakenodo, name, content, message):
    uploaded = _upload(test_client, ITALIA)

    response = _edit(test_client, uploaded["id"], title="No debe guardarse", new_files=[(io.BytesIO(content), name)])

    assert response.status_code == 400
    assert message in response.get_data(as_text=True)
    with test_client.application.app_context():
        dataset = _only_dataset_of(uploaded["user_id"])
        assert dataset.ds_meta_data.title == "Gira europea y asiática 2024"
        assert dataset.ds_meta_data.dataset_doi == uploaded["doi"]
        assert list(uploaded["files"]) == [hubfile.name for hubfile in dataset.files()]
