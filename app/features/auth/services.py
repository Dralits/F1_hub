import base64
import hashlib
import hmac
import io
import os
import secrets
import time
from datetime import datetime, timezone

import pyotp
import qrcode
import qrcode.image.svg
from flask_login import current_user, login_user
from splent_framework.configuration.configuration import uploads_folder_name
from splent_framework.services.BaseService import BaseService

from app.features.auth.models import TwoFactorRecoveryCode, User
from app.features.auth.repositories import UserRepository
from app.features.profile.models import UserProfile
from app.features.profile.repositories import UserProfileRepository


class AuthenticationService(BaseService):
    def __init__(self):
        super().__init__(UserRepository())
        self.user_profile_repository = UserProfileRepository()

    def authenticate(self, email, password) -> User | None:
        """Return the user if *email* and *password* match, without logging in."""
        user = self.repository.get_by_email(email)
        if user is not None and user.check_password(password):
            return user
        return None

    def login(self, email, password, remember=True):
        """Log in with the password alone.

        Refuses users with two-factor authentication active: for them the
        password is only the first step, and the login must go through
        ``auth.login_two_factor``.
        """
        user = self.authenticate(email, password)
        if user is None or user.two_factor_enabled:
            return False
        login_user(user, remember=remember)
        return True

    def is_email_available(self, email: str) -> bool:
        return self.repository.get_by_email(email) is None

    def create_with_profile(self, **kwargs):
        try:
            email = kwargs.pop("email", None)
            password = kwargs.pop("password", None)
            name = kwargs.pop("name", None)
            surname = kwargs.pop("surname", None)

            if not email:
                raise ValueError("Email is required.")
            if not password:
                raise ValueError("Password is required.")
            if not name:
                raise ValueError("Name is required.")
            if not surname:
                raise ValueError("Surname is required.")

            user_data = {"email": email, "password": password}

            profile_data = {
                "name": name,
                "surname": surname,
            }

            user = self.create(commit=False, **user_data)
            profile_data["user_id"] = user.id
            self.user_profile_repository.create(**profile_data)
            self.repository.session.commit()
        except Exception as exc:
            self.repository.session.rollback()
            raise exc
        return user

    def get_authenticated_user(self) -> User | None:
        if current_user.is_authenticated:
            return current_user
        return None

    def get_authenticated_user_profile(self) -> UserProfile | None:
        if current_user.is_authenticated:
            return current_user.profile
        return None

    def temp_folder_by_user(self, user: User) -> str:
        return os.path.join(uploads_folder_name(), "temp", str(user.id))


class TwoFactorService:
    """TOTP two-factor authentication and its single-use recovery codes."""

    #: Codes accepted one time step (30 s) either side of now, for clock drift.
    VALID_WINDOW = 1
    RECOVERY_CODE_COUNT = 10

    def __init__(self, session=None):
        from app import db

        self.session = session or db.session

    # ------------------------------------------------------------------ setup

    def issuer_name(self) -> str:
        return os.getenv("FLASK_APP_NAME") or "uvlhub"

    def start_setup(self, user: User) -> str:
        """Give *user* a TOTP secret to scan, keeping the one already pending."""
        if user.two_factor_enabled:
            raise ValueError("Two-factor authentication is already enabled.")
        if not user.two_factor_secret:
            user.two_factor_secret = pyotp.random_base32()
            user.two_factor_last_counter = None
            self.session.commit()
        return user.two_factor_secret

    def provisioning_uri(self, user: User) -> str:
        return pyotp.TOTP(user.two_factor_secret).provisioning_uri(name=user.email, issuer_name=self.issuer_name())

    @staticmethod
    def qr_code_data_uri(data: str) -> str:
        """Render *data* as an SVG QR code, as a data: URI for an <img> tag."""
        image = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10)
        buffer = io.BytesIO()
        image.save(buffer)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/svg+xml;base64,{encoded}"

    def enable(self, user: User, code: str) -> list[str] | None:
        """Activate 2FA if *code* is valid for the pending secret.

        Returns the new recovery codes in clear, to be shown once, or None if
        the code was wrong.
        """
        if user.two_factor_enabled or not user.two_factor_secret:
            return None
        if not self.verify_totp(user, code, commit=False):
            return None
        user.two_factor_enabled = True
        codes = self._replace_recovery_codes(user)
        self.session.commit()
        return codes

    def disable(self, user: User, code: str) -> bool:
        """Turn 2FA off after checking a current TOTP code or a recovery code."""
        if not user.two_factor_enabled:
            return False
        if not self.verify(user, code, commit=False):
            return False
        user.two_factor_enabled = False
        user.two_factor_secret = None
        user.two_factor_last_counter = None
        user.recovery_codes.clear()
        self.session.commit()
        return True

    def regenerate_recovery_codes(self, user: User, code: str) -> list[str] | None:
        """Replace every recovery code after checking a current TOTP code."""
        if not user.two_factor_enabled or not self.verify_totp(user, code, commit=False):
            return None
        codes = self._replace_recovery_codes(user)
        self.session.commit()
        return codes

    # ------------------------------------------------------------ verification

    def verify(self, user: User, code: str, commit: bool = True) -> bool:
        """Accept either a TOTP code or an unused recovery code."""
        if not user.two_factor_enabled:
            return False
        return self.verify_totp(user, code, commit=commit) or self.use_recovery_code(user, code, commit=commit)

    def verify_totp(self, user: User, code: str, commit: bool = True, for_time: float | None = None) -> bool:
        """Check a 6-digit TOTP code, refusing one already used (replay)."""
        if not user.two_factor_secret:
            return False
        code = "".join((code or "").split())
        if len(code) != 6 or not code.isdigit():
            return False

        totp = pyotp.TOTP(user.two_factor_secret)
        now = time.time() if for_time is None else for_time
        current_counter = totp.timecode(datetime.fromtimestamp(now, tz=timezone.utc))
        for offset in range(-self.VALID_WINDOW, self.VALID_WINDOW + 1):
            counter = current_counter + offset
            if not hmac.compare_digest(totp.generate_otp(counter), code):
                continue
            if user.two_factor_last_counter is not None and counter <= user.two_factor_last_counter:
                return False
            user.two_factor_last_counter = counter
            if commit:
                self.session.commit()
            return True
        return False

    def use_recovery_code(self, user: User, code: str, commit: bool = True) -> bool:
        """Consume a recovery code: valid once, then marked as used."""
        normalized = self.normalize_recovery_code(code)
        if not normalized:
            return False
        digest = self.hash_recovery_code(normalized)
        for recovery_code in user.recovery_codes:
            if recovery_code.used_at is None and hmac.compare_digest(recovery_code.code_hash, digest):
                recovery_code.used_at = datetime.now(timezone.utc)
                if commit:
                    self.session.commit()
                return True
        return False

    def remaining_recovery_codes(self, user: User) -> int:
        return sum(1 for code in user.recovery_codes if code.used_at is None)

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def normalize_recovery_code(code: str) -> str:
        return "".join(ch for ch in (code or "").lower() if ch.isalnum())

    @staticmethod
    def hash_recovery_code(normalized_code: str) -> str:
        return hashlib.sha256(normalized_code.encode("utf-8")).hexdigest()

    @staticmethod
    def generate_recovery_code() -> str:
        raw = secrets.token_hex(5)
        return f"{raw[:5]}-{raw[5:]}"

    def _replace_recovery_codes(self, user: User) -> list[str]:
        user.recovery_codes.clear()
        codes = [self.generate_recovery_code() for _ in range(self.RECOVERY_CODE_COUNT)]
        for code in codes:
            user.recovery_codes.append(
                TwoFactorRecoveryCode(code_hash=self.hash_recovery_code(self.normalize_recovery_code(code)))
            )
        return codes
