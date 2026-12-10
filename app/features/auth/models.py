from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app import db


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)

    email = db.Column(db.String(256), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    # Two-factor authentication (TOTP). The secret is written when the user
    # starts the setup and only counts once ``two_factor_enabled`` is set, after
    # the first code from the authenticator app has been confirmed.
    # ``two_factor_last_counter`` is the TOTP time step of the last code
    # accepted, so the same code cannot be replayed within its validity window.
    two_factor_secret = db.Column(db.String(32), nullable=True)
    two_factor_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    two_factor_last_counter = db.Column(db.BigInteger, nullable=True)

    recovery_codes = db.relationship(
        "TwoFactorRecoveryCode",
        backref="user",
        lazy=True,
        cascade="all, delete-orphan",
    )

    data_sets = db.relationship("BaseDataset", backref="user", lazy=True)
    profile = db.relationship("UserProfile", backref="user", uselist=False)

    def __init__(self, **kwargs):
        super(User, self).__init__(**kwargs)
        if "password" in kwargs:
            self.set_password(kwargs["password"])

    def __repr__(self):
        return f"<User {self.email}>"

    def set_password(self, password):
        self.password = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password, password)

    def temp_folder(self) -> str:
        from app.features.auth.services import AuthenticationService

        return AuthenticationService().temp_folder_by_user(self)


class TwoFactorRecoveryCode(db.Model):
    """A single-use code that replaces the TOTP code when the phone is lost.

    Only a SHA-256 digest of the code is stored: the codes are random with 50
    bits of entropy, so a slow password hash would add nothing but latency.
    """

    __tablename__ = "two_factor_recovery_code"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = db.Column(db.String(64), nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<TwoFactorRecoveryCode user={self.user_id} used={self.used_at is not None}>"
