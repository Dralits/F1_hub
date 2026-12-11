"""The cart: files of published datasets, picked on dataset pages or whole from explore, downloaded together.

An anonymous visitor's cart lives in the session; a logged-in user's cart is
stored, so it is kept between sessions, and the anonymous cart joins it on
login. The download is one ZIP with a folder per dataset the files come from,
and the download of each file is recorded.
"""

import io
import zipfile

import pytest

from app.features.dataset.models import CartItem
from app.features.dataset.repositories import DSMetaDataRepository
from app.features.dataset.tests.conftest import (
    ITALIA,
    MODEL,
    SINGAPUR,
    add_to_cart,
    cart_page,
    metadata,
    publish_uvl,
)
from app.features.f1_dataset.tests.conftest import data_file, signup
from app.features.hubfile.models import Hubfile, HubfileDownloadRecord

pytestmark = pytest.mark.integration


def _log_in(test_client, email):
    return test_client.post("/login", data={"email": email, "password": "secret123"})


def _zip(response) -> zipfile.ZipFile:
    assert response.status_code == 200
    assert response.mimetype == "application/zip"
    return zipfile.ZipFile(io.BytesIO(response.data))


# ── the cart page and adding files ───────────────────────────────────────────


def test_an_empty_cart_explains_how_to_fill_it(test_client):
    body = cart_page(test_client)

    assert 'id="empty_cart"' in body
    assert 'id="cart_count">0<' in body
    assert 'id="download_cart"' not in body


def test_a_published_dataset_page_lets_any_visitor_add_its_files(test_client, published_sources):
    body = test_client.get(f"/doi/{published_sources['italia']['doi']}/").get_data(as_text=True)

    assert 'id="cart_files_form"' in body
    assert f'id="cart_file_{published_sources["italia"]["file"]}"' in body


def test_added_files_are_listed_with_the_dataset_they_come_from(test_client, published_sources):
    italia, singapur = published_sources["italia"], published_sources["singapur"]

    response = add_to_cart(test_client, italia["file"], next_url=f"/doi/{italia['doi']}/")
    add_to_cart(test_client, singapur["file"])

    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/doi/{italia['doi']}/")
    body = cart_page(test_client)
    assert ITALIA in body and SINGAPUR in body
    assert "Monza 2024" in body and "Singapur 2024" in body
    assert 'id="cart_count">2<' in body
    assert 'id="download_cart"' in body


def test_adding_a_file_twice_keeps_it_once(test_client, published_sources):
    file_id = published_sources["italia"]["file"]

    add_to_cart(test_client, file_id)
    add_to_cart(test_client, file_id)

    assert 'id="cart_count">1<' in cart_page(test_client)


def test_next_must_be_a_path_of_the_site(test_client, published_sources):
    response = add_to_cart(test_client, published_sources["italia"]["file"], next_url="https://evil.example.com/")

    assert response.headers["Location"].endswith("/dataset/cart")


def test_unknown_files_are_not_added(test_client, published_sources):
    add_to_cart(test_client, 999999)

    body = cart_page(test_client)
    assert "Choose files that exist." in body
    assert 'id="empty_cart"' in body


def test_files_of_an_unpublished_dataset_are_not_added(test_client, published_sources):
    with test_client.application.app_context():
        file_id = published_sources["italia"]["file"]
        dataset = DSMetaDataRepository().session.get(Hubfile, file_id).data_set
        DSMetaDataRepository().update(dataset.ds_meta_data_id, dataset_doi=None)

    add_to_cart(test_client, file_id)

    body = cart_page(test_client)
    assert "Only files of published datasets can be added to the cart." in body
    assert 'id="empty_cart"' in body


def test_files_of_different_types_can_share_the_cart(test_client, published_sources):
    with test_client.application.app_context():
        user_id = DSMetaDataRepository().session.get(Hubfile, published_sources["italia"]["file"]).data_set.user_id
    uvl = publish_uvl(test_client, user_id, "Coches", {"car.uvl": MODEL})

    add_to_cart(test_client, published_sources["italia"]["file"], uvl["files"][0])

    body = cart_page(test_client)
    assert 'id="cart_count">2<' in body
    assert "car.uvl" in body and ITALIA in body


def test_a_file_can_be_removed_and_the_cart_emptied(test_client, published_sources):
    italia, singapur = published_sources["italia"]["file"], published_sources["singapur"]["file"]
    add_to_cart(test_client, italia, singapur)

    test_client.post(f"/dataset/cart/remove/{italia}")
    assert 'id="cart_count">1<' in cart_page(test_client)

    test_client.post("/dataset/cart/clear")
    assert 'id="empty_cart"' in cart_page(test_client)


# ── adding whole datasets from explore ───────────────────────────────────────


def test_explore_adds_every_file_of_a_dataset_and_answers_the_count(test_client, published_sources):
    response = test_client.post("/dataset/cart/add", json={"dataset_id": published_sources["italia"]["id"]})

    assert response.status_code == 200
    assert response.json == {"message": "1 file(s) added to your cart.", "count": 1}
    assert ITALIA in cart_page(test_client)


def test_explore_cannot_add_a_dataset_that_does_not_exist(test_client):
    response = test_client.post("/dataset/cart/add", json={"dataset_id": 999999})

    assert response.status_code == 400
    assert response.json == {"message": "Choose a dataset that exists.", "count": 0}


# ── the cart of a logged-in user ─────────────────────────────────────────────


def test_a_logged_in_users_cart_is_kept_between_sessions(test_client, f1_sources):
    add_to_cart(test_client, f1_sources["italia"]["file"])
    test_client.get("/logout")

    # Out of their session, the cart is not there; another user does not see it.
    assert 'id="empty_cart"' in cart_page(test_client)
    signup(test_client, "other@example.com")
    assert 'id="empty_cart"' in cart_page(test_client)
    test_client.get("/logout")

    _log_in(test_client, "builder@example.com")
    body = cart_page(test_client)
    assert ITALIA in body
    assert 'id="cart_count">1<' in body
    with test_client.application.app_context():
        assert CartItem.query.count() == 1


def test_a_logged_in_user_can_remove_files_and_empty_the_cart(test_client, f1_sources):
    italia, singapur = f1_sources["italia"]["file"], f1_sources["singapur"]["file"]
    add_to_cart(test_client, italia, singapur)

    test_client.post(f"/dataset/cart/remove/{italia}")
    assert 'id="cart_count">1<' in cart_page(test_client)

    test_client.post("/dataset/cart/clear")
    assert 'id="empty_cart"' in cart_page(test_client)
    with test_client.application.app_context():
        assert CartItem.query.count() == 0


def test_the_anonymous_cart_joins_the_stored_cart_on_login(test_client, f1_sources):
    italia, singapur = f1_sources["italia"]["file"], f1_sources["singapur"]["file"]
    add_to_cart(test_client, italia)
    test_client.get("/logout")

    add_to_cart(test_client, italia, singapur)
    _log_in(test_client, "builder@example.com")

    body = cart_page(test_client)
    assert ITALIA in body and SINGAPUR in body
    assert 'id="cart_count">2<' in body
    with test_client.application.app_context():
        assert CartItem.query.count() == 2


def test_the_anonymous_cart_joins_a_new_account(test_client, published_sources):
    add_to_cart(test_client, published_sources["italia"]["file"])

    signup(test_client, "newcomer@example.com")

    assert 'id="cart_count">1<' in cart_page(test_client)
    with test_client.application.app_context():
        assert CartItem.query.count() == 1


def test_a_file_removed_from_its_dataset_leaves_every_cart(test_client, f1_sources):
    italia = f1_sources["italia"]
    add_to_cart(test_client, italia["file"])
    test_client.get("/logout")

    # The author publishes a new version of the source without that file.
    _log_in(test_client, "author@example.com")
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
        assert CartItem.query.count() == 0


# ── downloading the cart ─────────────────────────────────────────────────────


def test_the_download_has_a_folder_per_dataset_with_its_files(test_client, published_sources):
    italia, singapur = published_sources["italia"], published_sources["singapur"]
    add_to_cart(test_client, italia["file"], singapur["file"])

    archive = _zip(test_client.get("/dataset/cart/download"))

    assert sorted(archive.namelist()) == [
        f"Monza_2024_{italia['id']}/{ITALIA}",
        f"Singapur_2024_{singapur['id']}/{SINGAPUR}",
    ]
    assert archive.read(f"Monza_2024_{italia['id']}/{ITALIA}") == data_file(ITALIA)
    assert archive.read(f"Singapur_2024_{singapur['id']}/{SINGAPUR}") == data_file(SINGAPUR)


def test_the_download_of_each_file_is_recorded(test_client, f1_sources):
    italia, singapur = f1_sources["italia"]["file"], f1_sources["singapur"]["file"]
    add_to_cart(test_client, italia, singapur)

    response = test_client.get("/dataset/cart/download")

    assert response.status_code == 200
    assert "file_download_cookie=" in response.headers.get("Set-Cookie", "")
    with test_client.application.app_context():
        records = HubfileDownloadRecord.query.all()
        assert sorted(record.file_id for record in records) == sorted([italia, singapur])
        assert all(record.user_id is not None for record in records)

    # The same visitor downloading again is not counted twice.
    test_client.get("/dataset/cart/download")
    with test_client.application.app_context():
        assert HubfileDownloadRecord.query.count() == 2


def test_an_anonymous_download_is_recorded_without_a_user(test_client, published_sources):
    add_to_cart(test_client, published_sources["italia"]["file"])

    test_client.get("/dataset/cart/download")

    with test_client.application.app_context():
        records = HubfileDownloadRecord.query.all()
        assert [(record.file_id, record.user_id) for record in records] == [(published_sources["italia"]["file"], None)]


def test_an_empty_cart_cannot_be_downloaded(test_client):
    response = test_client.get("/dataset/cart/download")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dataset/cart")
    assert "Your cart is empty." in cart_page(test_client)
