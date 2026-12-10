"""HTTP tests for two-factor authentication: activation, login, recovery codes
and deactivation, through the Flask test client and a real database."""

import time

import pyotp
import pytest

from app import db
from app.features.auth.models import TwoFactorRecoveryCode
from app.features.auth.repositories import UserRepository
from app.features.auth.services import AuthenticationService, TwoFactorService

pytestmark = pytest.mark.integration

EMAIL = "twofa@example.com"
PASSWORD = "twofapass"


def signup(test_client, email=EMAIL):
    return test_client.post(
        "/signup/",
        data={"email": email, "password": PASSWORD, "name": "Two", "surname": "Factor"},
        follow_redirects=False,
    )


def enable_two_factor(test_app, email=EMAIL):
    """Turn 2FA on for *email* straight in the DB; return (secret, recovery codes)."""
    with test_app.app_context():
        user = UserRepository().get_by_email(email)
        service = TwoFactorService()
        secret = service.start_setup(user)
        codes = service.enable(user, pyotp.TOTP(secret).now())
        # Forget the code used to enable, so the tests can use the current one.
        user.two_factor_last_counter = None
        db.session.commit()
        return secret, codes


def reset_last_counter(test_app, email=EMAIL):
    with test_app.app_context():
        user = UserRepository().get_by_email(email)
        user.two_factor_last_counter = None
        db.session.commit()


def get_user(test_app, email=EMAIL):
    with test_app.app_context():
        user = UserRepository().get_by_email(email)
        db.session.expunge(user)
        return user


def is_logged_in(test_client):
    return test_client.get("/profile/summary", follow_redirects=False).status_code == 200


def password_step(test_client, remember=False, email=EMAIL):
    data = {"email": email, "password": PASSWORD}
    if remember:
        data["remember_me"] = "y"
    return test_client.post("/login", data=data, follow_redirects=False)


def code_step(test_client, code):
    return test_client.post("/login/two-factor", data={"code": code}, follow_redirects=False)


def two_factor_user(test_app, test_client):
    """A user with 2FA on, logged out; return (secret, recovery codes)."""
    signup(test_client)
    secret, codes = enable_two_factor(test_app)
    test_client.get("/logout")
    return secret, codes


# ------------------------------------------------------------------ activation


def test_two_factor_page_requires_login(test_client):
    response = test_client.get("/two-factor", follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]


def test_setup_page_shows_qr_code_and_secret(test_app, test_client):
    signup(test_client)

    response = test_client.get("/two-factor")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "data:image/svg+xml;base64," in body
    user = get_user(test_app)
    assert user.two_factor_secret and user.two_factor_secret in body
    assert user.two_factor_enabled is False


def test_setup_keeps_the_same_secret_on_reload(test_app, test_client):
    signup(test_client)
    test_client.get("/two-factor")
    first = get_user(test_app).two_factor_secret
    test_client.get("/two-factor")
    assert get_user(test_app).two_factor_secret == first


def test_activation_with_invalid_code_keeps_2fa_disabled(test_app, test_client):
    signup(test_client)
    test_client.get("/two-factor")

    response = test_client.post("/two-factor/enable", data={"code": "000000"})

    assert response.status_code == 200
    assert "Invalid authentication code" in response.get_data(as_text=True)
    assert get_user(test_app).two_factor_enabled is False


def test_activation_with_valid_code_enables_2fa_and_shows_recovery_codes(test_app, test_client):
    signup(test_client)
    test_client.get("/two-factor")
    secret = get_user(test_app).two_factor_secret

    response = test_client.post("/two-factor/enable", data={"code": pyotp.TOTP(secret).now()})

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert get_user(test_app).two_factor_enabled is True
    with test_app.app_context():
        stored = TwoFactorRecoveryCode.query.all()
        assert len(stored) == TwoFactorService.RECOVERY_CODE_COUNT
        for row in stored:
            # Only the hash is stored, never the code shown to the user.
            assert row.code_hash not in body
            assert len(row.code_hash) == 64


def test_manage_page_shown_once_enabled(test_app, test_client):
    signup(test_client)
    enable_two_factor(test_app)

    body = test_client.get("/two-factor").get_data(as_text=True)

    assert "is <b>enabled</b>" in body
    assert "data:image/svg+xml" not in body


# ----------------------------------------------------------------------- login


def test_login_without_2fa_is_unchanged(test_client):
    signup(test_client)
    test_client.get("/logout")

    response = password_step(test_client)

    assert response.status_code in (302, 303)
    assert "/login/two-factor" not in response.headers["Location"]
    assert is_logged_in(test_client)


def test_password_alone_does_not_log_in_when_2fa_is_active(test_app, test_client):
    two_factor_user(test_app, test_client)

    response = password_step(test_client)

    assert response.status_code in (302, 303)
    assert "/login/two-factor" in response.headers["Location"]
    assert not is_logged_in(test_client)


def test_login_with_valid_totp_code(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    password_step(test_client)

    response = code_step(test_client, pyotp.TOTP(secret).now())

    assert response.status_code in (302, 303)
    assert is_logged_in(test_client)


def test_login_with_invalid_totp_code(test_app, test_client):
    two_factor_user(test_app, test_client)
    password_step(test_client)

    response = code_step(test_client, "000000")

    assert response.status_code == 200
    assert "Invalid authentication code" in response.get_data(as_text=True)
    assert not is_logged_in(test_client)


def test_totp_code_cannot_be_reused_to_log_in_again(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    code = pyotp.TOTP(secret).now()
    password_step(test_client)
    code_step(test_client, code)
    test_client.get("/logout")

    password_step(test_client)
    response = code_step(test_client, code)

    assert response.status_code == 200
    assert not is_logged_in(test_client)


def test_too_many_invalid_codes_restart_the_login(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    password_step(test_client)

    for _ in range(5):
        response = code_step(test_client, "000000")

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/login")
    # The pending login is gone: even a valid code needs the password again.
    response = code_step(test_client, pyotp.TOTP(secret).now())
    assert response.headers["Location"].endswith("/login")
    assert not is_logged_in(test_client)


def test_code_step_without_password_redirects_to_login(test_client):
    response = test_client.get("/login/two-factor", follow_redirects=False)
    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/login")


def test_pending_login_expires(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    password_step(test_client)
    with test_client.session_transaction() as sess:
        sess["two_factor_pending"]["expires_at"] = time.time() - 1
        sess.modified = True

    response = code_step(test_client, pyotp.TOTP(secret).now())

    assert response.status_code in (302, 303)
    assert not is_logged_in(test_client)


def test_remember_me_cookie_only_issued_after_second_factor(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    test_client.delete_cookie("remember_token")

    password_step(test_client, remember=True)
    assert test_client.get_cookie("remember_token") is None

    code_step(test_client, pyotp.TOTP(secret).now())
    assert test_client.get_cookie("remember_token") is not None


def test_no_remember_me_cookie_when_not_requested(test_app, test_client):
    secret, _ = two_factor_user(test_app, test_client)
    test_client.delete_cookie("remember_token")

    password_step(test_client, remember=False)
    code_step(test_client, pyotp.TOTP(secret).now())

    assert is_logged_in(test_client)
    assert test_client.get_cookie("remember_token") is None


def test_service_login_refuses_password_only_for_2fa_users(test_app, test_client):
    two_factor_user(test_app, test_client)
    with test_app.test_request_context():
        assert AuthenticationService().login(EMAIL, PASSWORD) is False


# -------------------------------------------------------------- recovery codes


def test_login_with_recovery_code_works_once(test_app, test_client):
    _, codes = two_factor_user(test_app, test_client)

    password_step(test_client)
    response = code_step(test_client, codes[0])
    assert response.status_code in (302, 303)
    assert is_logged_in(test_client)
    test_client.get("/logout")

    password_step(test_client)
    response = code_step(test_client, codes[0])
    assert response.status_code == 200
    assert not is_logged_in(test_client)

    with test_app.app_context():
        user = UserRepository().get_by_email(EMAIL)
        assert TwoFactorService().remaining_recovery_codes(user) == len(codes) - 1


def test_regenerate_recovery_codes_invalidates_old_ones(test_app, test_client):
    signup(test_client)
    secret, old_codes = enable_two_factor(test_app)

    response = test_client.post("/two-factor/recovery-codes", data={"code": pyotp.TOTP(secret).now()})
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert old_codes[0] not in body

    test_client.get("/logout")
    password_step(test_client)
    assert code_step(test_client, old_codes[0]).status_code == 200
    assert not is_logged_in(test_client)


def test_regenerate_recovery_codes_with_invalid_code_keeps_old_ones(test_app, test_client):
    signup(test_client)
    _, old_codes = enable_two_factor(test_app)

    response = test_client.post("/two-factor/recovery-codes", data={"code": "000000"})

    assert response.status_code == 200
    assert "Invalid authentication code" in response.get_data(as_text=True)
    with test_app.app_context():
        user = UserRepository().get_by_email(EMAIL)
        assert TwoFactorService().use_recovery_code(user, old_codes[1]) is True


# ---------------------------------------------------------------- deactivation


def test_disable_with_invalid_code_keeps_2fa_on(test_app, test_client):
    signup(test_client)
    enable_two_factor(test_app)

    response = test_client.post("/two-factor/disable", data={"code": "000000"})

    assert response.status_code == 200
    assert "Invalid authentication code" in response.get_data(as_text=True)
    assert get_user(test_app).two_factor_enabled is True


def test_disable_with_valid_code_turns_2fa_off(test_app, test_client):
    signup(test_client)
    secret, _ = enable_two_factor(test_app)

    response = test_client.post("/two-factor/disable", data={"code": pyotp.TOTP(secret).now()})

    assert response.status_code in (302, 303)
    user = get_user(test_app)
    assert user.two_factor_enabled is False
    assert user.two_factor_secret is None
    with test_app.app_context():
        assert TwoFactorRecoveryCode.query.count() == 0

    # And the next login needs the password only.
    test_client.get("/logout")
    response = password_step(test_client)
    assert "/login/two-factor" not in response.headers["Location"]
    assert is_logged_in(test_client)


def test_disable_with_recovery_code(test_app, test_client):
    signup(test_client)
    _, codes = enable_two_factor(test_app)

    response = test_client.post("/two-factor/disable", data={"code": codes[0]})

    assert response.status_code in (302, 303)
    assert get_user(test_app).two_factor_enabled is False


def test_disable_requires_login(test_client):
    response = test_client.post("/two-factor/disable", data={"code": "000000"}, follow_redirects=False)
    assert response.status_code in (302, 303)
    assert "/login" in response.headers["Location"]
