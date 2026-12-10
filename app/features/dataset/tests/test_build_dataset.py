"""Building a dataset of one's own from the files in the cart.

The user adds files of published datasets to the cart and builds a new dataset
from it on the cart page. The new dataset is created and published on fakenodo
as an upload is, and each of its files keeps its provenance: the dataset and
DOI it was taken from, shown on the new dataset's page.
"""

import hashlib
import io

import pytest

from app.features.dataset.models import BaseDataset, FileProvenance, UVLDataset
from app.features.dataset.repositories import DSMetaDataRepository
from app.features.dataset.services import DataSetService
from app.features.dataset.tests.conftest import (
    ITALIA,
    MODEL,
    SINGAPUR,
    add_to_cart,
    cart_page,
    dataset_titled,
    metadata,
    publish_uvl,
    upload_f1,
)
from app.features.f1_dataset.models import F1Dataset
from app.features.f1_dataset.tests.conftest import data_file, signup
from app.features.hubfile.models import Hubfile

pytestmark = pytest.mark.integration


def _build(test_client, **overrides):
    return test_client.post("/dataset/cart", data=metadata(**overrides))


def test_anonymous_visitors_are_asked_to_log_in_to_build(test_client, published_sources):
    add_to_cart(test_client, published_sources["italia"]["file"])

    body = cart_page(test_client)

    assert 'id="login_to_build"' in body
    assert 'id="build_dataset_form"' not in body
    response = _build(test_client)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_an_f1_dataset_is_built_published_and_keeps_the_provenance_of_its_files(test_client, f1_sources):
    italia, singapur = f1_sources["italia"], f1_sources["singapur"]
    add_to_cart(test_client, italia["file"], singapur["file"])

    response = _build(test_client)

    with test_client.application.app_context():
        dataset = dataset_titled("Mi selección")
        assert isinstance(dataset, F1Dataset)
        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/doi/{dataset.ds_meta_data.dataset_doi}/")
        assert dataset.ds_meta_data.dataset_doi not in (italia["doi"], singapur["doi"])
        assert dataset.grand_prix_count == 2
        assert dataset.countries == ["Italia", "Singapur"]
        assert [author.name for author in dataset.ds_meta_data.authors] == ["Alonso, Fernando"]

        provenance = {p.file.name: p for p in dataset.get_provenance()}
        assert provenance[ITALIA].source_file_id == italia["file"]
        assert provenance[ITALIA].source_dataset_id == italia["id"]
        assert provenance[ITALIA].source_dataset_title == "Monza 2024"
        assert provenance[ITALIA].source_dataset_doi == italia["doi"]
        assert provenance[SINGAPUR].source_dataset_doi == singapur["doi"]

        folder = DataSetService.dataset_folder(dataset)
        for hubfile in dataset.files():
            with open(f"{folder}/{hubfile.name}", "rb") as handle:
                assert hashlib.md5(handle.read()).hexdigest() == hubfile.checksum
        # The sources keep their files.
        assert len(dataset_titled("Monza 2024").files()) == 1

    # The cart is emptied once the dataset is built.
    assert 'id="empty_cart"' in cart_page(test_client)


def test_the_new_dataset_page_links_each_file_to_its_source(test_client, f1_sources):
    italia, singapur = f1_sources["italia"], f1_sources["singapur"]
    add_to_cart(test_client, italia["file"], singapur["file"])

    page = test_client.get(_build(test_client).headers["Location"]).get_data(as_text=True)

    assert 'id="provenance"' in page
    for source, title in ((italia, "Monza 2024"), (singapur, "Singapur 2024")):
        assert f'href="/doi/{source["doi"]}/"' in page
        assert title in page
        assert test_client.get(f"/doi/{source['doi']}/").status_code == 200


def test_a_dataset_uploaded_as_usual_shows_no_provenance(test_client, f1_sources):
    page = test_client.get(f"/doi/{f1_sources['italia']['doi']}/").get_data(as_text=True)

    assert 'id="provenance"' not in page


def test_a_uvl_dataset_is_built_with_a_feature_model_per_file_and_renames_repeated_names(test_client, f1_sources):
    with test_client.application.app_context():
        user_id = DSMetaDataRepository().session.get(Hubfile, f1_sources["italia"]["file"]).data_set.user_id
    first = publish_uvl(test_client, user_id, "Coches", {"model.uvl": MODEL})
    second = publish_uvl(test_client, user_id, "Motos", {"model.uvl": MODEL + b"            Wheel\n"})
    add_to_cart(test_client, first["files"][0], second["files"][0])

    assert _build(test_client, title="Vehículos").status_code == 302

    with test_client.application.app_context():
        dataset = dataset_titled("Vehículos")
        assert isinstance(dataset, UVLDataset)
        assert dataset.ds_meta_data.dataset_doi
        assert sorted(hubfile.name for hubfile in dataset.files()) == ["model (1).uvl", "model.uvl"]
        assert len(dataset.feature_models) == 2
        provenance = {p.file.name: p for p in dataset.get_provenance()}
        assert provenance["model (1).uvl"].source_file_name == "model.uvl"
        assert provenance["model (1).uvl"].source_dataset_doi == second["doi"]
        assert provenance["model.uvl"].source_dataset_doi == first["doi"]


def test_a_cart_with_files_of_two_types_cannot_be_built(test_client, f1_sources):
    with test_client.application.app_context():
        user_id = DSMetaDataRepository().session.get(Hubfile, f1_sources["italia"]["file"]).data_set.user_id
    uvl = publish_uvl(test_client, user_id, "Coches", {"car.uvl": MODEL})
    add_to_cart(test_client, f1_sources["italia"]["file"], uvl["files"][0])

    response = _build(test_client)

    assert response.status_code == 400
    assert "A dataset holds files of one type only" in response.get_data(as_text=True)
    with test_client.application.app_context():
        assert BaseDataset.query.count() == 3
    assert 'id="cart_count">2<' in cart_page(test_client)


def test_a_race_taken_twice_is_rejected_and_nothing_is_created(test_client, f1_sources):
    test_client.get("/logout")
    signup(test_client, "author2@example.com")
    copy = upload_f1(test_client, ITALIA, "Monza otra vez")
    add_to_cart(test_client, f1_sources["italia"]["file"], copy["file"])

    response = _build(test_client)

    assert response.status_code == 400
    assert "ya está en" in response.get_data(as_text=True)
    with test_client.application.app_context():
        assert BaseDataset.query.count() == 3
        assert FileProvenance.query.count() == 0
    assert 'id="cart_count">2<' in cart_page(test_client)


def test_the_metadata_is_required(test_client, f1_sources):
    add_to_cart(test_client, f1_sources["italia"]["file"])

    response = _build(test_client, title="")

    assert response.status_code == 400
    with test_client.application.app_context():
        assert BaseDataset.query.count() == 2


def test_an_empty_cart_cannot_be_built(test_client, f1_sources):
    response = _build(test_client)

    assert response.status_code == 400
    assert "Your cart is empty." in response.get_data(as_text=True)


def test_provenance_outlives_a_new_version_of_the_source(test_client, f1_sources):
    italia = f1_sources["italia"]
    add_to_cart(test_client, italia["file"])
    _build(test_client)

    # The author of the source publishes a new version of it, with another race.
    test_client.get("/logout")
    test_client.post("/login", data={"email": "author@example.com", "password": "secret123"})
    edit = test_client.post(
        f"/dataset/{italia['id']}/edit",
        data={
            **metadata(title="Monza 2024", publication_doi=""),
            "new_files": (io.BytesIO(data_file(SINGAPUR)), SINGAPUR),
        },
        content_type="multipart/form-data",
    )
    assert edit.status_code == 302

    with test_client.application.app_context():
        provenance = dataset_titled("Mi selección").get_provenance()[0]
        assert provenance.source_dataset_doi == italia["doi"]
        new_doi = dataset_titled("Monza 2024").ds_meta_data.dataset_doi
    assert new_doi != italia["doi"]
    # The old DOI of the provenance leads to the current version of the source.
    response = test_client.get(f"/doi/{italia['doi']}/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{new_doi}/")


def test_removing_a_file_of_the_built_dataset_drops_its_provenance(test_client, f1_sources):
    add_to_cart(test_client, f1_sources["italia"]["file"], f1_sources["singapur"]["file"])
    _build(test_client)
    with test_client.application.app_context():
        built = dataset_titled("Mi selección")
        built_id = built.id
        removed = next(hubfile.id for hubfile in built.files() if hubfile.name == SINGAPUR)

    edit = test_client.post(
        f"/dataset/{built_id}/edit",
        data={**metadata(publication_doi=""), "remove_files": [removed]},
        content_type="multipart/form-data",
    )

    assert edit.status_code == 302
    with test_client.application.app_context():
        assert [p.file.name for p in dataset_titled("Mi selección").get_provenance()] == [ITALIA]
        assert FileProvenance.query.count() == 1


def test_provenance_outlives_the_removal_of_the_source_file(test_client, f1_sources):
    italia = f1_sources["italia"]
    add_to_cart(test_client, italia["file"])
    _build(test_client)

    # The author of the source replaces its only file.
    test_client.get("/logout")
    test_client.post("/login", data={"email": "author@example.com", "password": "secret123"})
    edit = test_client.post(
        f"/dataset/{italia['id']}/edit",
        data={
            **metadata(title="Monza 2024", publication_doi=""),
            "remove_files": [italia["file"]],
            "new_files": (io.BytesIO(data_file(SINGAPUR)), SINGAPUR),
        },
        content_type="multipart/form-data",
    )
    assert edit.status_code == 302

    with test_client.application.app_context():
        provenance = dataset_titled("Mi selección").get_provenance()[0]
        assert provenance.source_file_id is None
        assert provenance.source_file_name == ITALIA
        assert provenance.source_dataset_id == italia["id"]
        assert provenance.source_dataset_doi == italia["doi"]


# ── naming ───────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_repeated_file_names_get_a_number():
    files = [Hubfile(name="a.csv"), Hubfile(name="b.csv"), Hubfile(name="a.csv"), Hubfile(name="a.csv")]

    assert DataSetService._unique_names(files) == ["a.csv", "b.csv", "a (1).csv", "a (2).csv"]
