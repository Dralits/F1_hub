"""Unit tests for two-factor authentication — TOTP and recovery codes, no DB."""

import time

import pyotp
import pytest

from app.features.auth.models import TwoFactorRecoveryCode, User
from app.features.auth.services import TwoFactorService

pytestmark = pytest.mark.unit

SECRET = "JBSWY3DPEHPK3PXP"


def make_user(enabled=True):
    user = User(email="totp@example.com")
    user.two_factor_secret = SECRET
    user.two_factor_enabled = enabled
    user.two_factor_last_counter = None
    return user


def test_valid_totp_code_is_accepted():
    user = make_user()
    now = time.time()
    code = pyotp.TOTP(SECRET).at(now)
    assert TwoFactorService().verify_totp(user, code, commit=False, for_time=now) is True


def test_code_from_the_neighbouring_time_step_is_accepted():
    user = make_user()
    now = time.time()
    code = pyotp.TOTP(SECRET).at(now - 30)
    assert TwoFactorService().verify_totp(user, code, commit=False, for_time=now) is True


def test_code_outside_the_window_is_rejected():
    user = make_user()
    now = time.time()
    code = pyotp.TOTP(SECRET).at(now - 300)
    assert TwoFactorService().verify_totp(user, code, commit=False, for_time=now) is False


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", None])
def test_malformed_codes_are_rejected(code):
    assert TwoFactorService().verify_totp(make_user(), code, commit=False) is False


def test_code_cannot_be_replayed():
    user = make_user()
    now = time.time()
    code = pyotp.TOTP(SECRET).at(now)
    service = TwoFactorService()
    assert service.verify_totp(user, code, commit=False, for_time=now) is True
    assert service.verify_totp(user, code, commit=False, for_time=now) is False


def test_code_with_spaces_is_accepted():
    user = make_user()
    now = time.time()
    code = pyotp.TOTP(SECRET).at(now)
    assert TwoFactorService().verify_totp(user, f"{code[:3]} {code[3:]}", commit=False, for_time=now) is True


def test_user_without_secret_never_verifies():
    user = User(email="nosecret@example.com")
    assert TwoFactorService().verify_totp(user, "123456", commit=False) is False


def test_recovery_codes_are_random_and_formatted():
    codes = {TwoFactorService.generate_recovery_code() for _ in range(50)}
    assert len(codes) == 50
    for code in codes:
        assert len(code) == 11 and code[5] == "-"


def test_recovery_code_hash_is_not_the_code():
    normalized = TwoFactorService.normalize_recovery_code("ABCDE-12345")
    assert normalized == "abcde12345"
    digest = TwoFactorService.hash_recovery_code(normalized)
    assert digest != normalized
    assert len(digest) == 64


def test_recovery_code_is_single_use():
    user = make_user()
    service = TwoFactorService()
    code = "abcde-12345"
    user.recovery_codes.append(
        TwoFactorRecoveryCode(code_hash=service.hash_recovery_code(service.normalize_recovery_code(code)))
    )
    assert service.use_recovery_code(user, "ABCDE 12345", commit=False) is True
    assert service.use_recovery_code(user, code, commit=False) is False
    assert service.remaining_recovery_codes(user) == 0


def test_verify_refuses_users_without_2fa_enabled():
    user = make_user(enabled=False)
    code = pyotp.TOTP(SECRET).now()
    assert TwoFactorService().verify(user, code, commit=False) is False


def test_qr_code_is_an_svg_data_uri():
    uri = TwoFactorService.qr_code_data_uri("otpauth://totp/x?secret=" + SECRET)
    assert uri.startswith("data:image/svg+xml;base64,")
