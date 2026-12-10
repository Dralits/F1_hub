import time

from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from splent_framework.utils.form_helpers import form_error

from app.features.auth import auth_bp
from app.features.auth.forms import LoginForm, SignupForm, TwoFactorCodeForm
from app.features.auth.repositories import UserRepository
from app.features.auth.services import AuthenticationService, TwoFactorService
from app.features.profile.services import UserProfileService

authentication_service = AuthenticationService()
user_profile_service = UserProfileService()
user_repository = UserRepository()

#: Session key holding a login that passed the password and waits for 2FA.
PENDING_2FA_KEY = "two_factor_pending"
#: Seconds the user has to type the second factor after the password.
PENDING_2FA_TTL = 300
#: Wrong codes allowed before the password has to be typed again.
PENDING_2FA_MAX_ATTEMPTS = 5


@auth_bp.route("/signup/", methods=["GET", "POST"])
def show_signup_form():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    form = SignupForm()
    if form.validate_on_submit():
        email = form.email.data
        if not authentication_service.is_email_available(email):
            return form_error("auth/signup_form.html", form, {"email": [f"{email} in use"]})

        user = authentication_service.create_with_profile(**form.data)
        login_user(user, remember=True)
        return redirect(url_for("public.index"))

    return render_template("auth/signup_form.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    form = LoginForm()
    if request.method == "POST" and form.validate_on_submit():
        user = authentication_service.authenticate(form.email.data, form.password.data)
        if user is None:
            return form_error("auth/login_form.html", form, {"credentials": ["Invalid credentials"]})

        remember = bool(form.remember_me.data)
        if user.two_factor_enabled:
            # The password is right, but the session is not logged in (and no
            # remember-me cookie is issued) until the second factor is checked.
            session.pop(PENDING_2FA_KEY, None)
            session[PENDING_2FA_KEY] = {
                "user_id": user.id,
                "remember": remember,
                "expires_at": time.time() + PENDING_2FA_TTL,
                "attempts": 0,
            }
            return redirect(url_for("auth.login_two_factor"))

        login_user(user, remember=remember)
        return redirect(url_for("public.index"))

    return render_template("auth/login_form.html", form=form)


@auth_bp.route("/login/two-factor", methods=["GET", "POST"])
def login_two_factor():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    pending = session.get(PENDING_2FA_KEY)
    user = _pending_two_factor_user(pending)
    if user is None:
        session.pop(PENDING_2FA_KEY, None)
        flash("Your login session expired. Please log in again.", "error")
        return redirect(url_for("auth.login"))

    form = TwoFactorCodeForm()
    if request.method == "POST" and form.validate_on_submit():
        if TwoFactorService().verify(user, form.code.data):
            session.pop(PENDING_2FA_KEY, None)
            login_user(user, remember=pending.get("remember", False))
            return redirect(url_for("public.index"))

        pending["attempts"] = pending.get("attempts", 0) + 1
        if pending["attempts"] >= PENDING_2FA_MAX_ATTEMPTS:
            session.pop(PENDING_2FA_KEY, None)
            flash("Too many invalid codes. Please log in again.", "error")
            return redirect(url_for("auth.login"))
        session[PENDING_2FA_KEY] = pending
        form.code.errors = ["Invalid authentication code"]

    return render_template("auth/two_factor_login.html", form=form)


@auth_bp.route("/logout")
def logout():
    session.pop(PENDING_2FA_KEY, None)
    logout_user()
    return redirect(url_for("public.index"))


# --------------------------------------------------------------------------
# Two-factor management, reached from the user's profile.
# --------------------------------------------------------------------------


@auth_bp.route("/two-factor", methods=["GET"])
@login_required
def two_factor():
    service = TwoFactorService()
    form = TwoFactorCodeForm()
    if current_user.two_factor_enabled:
        return render_template(
            "auth/two_factor_manage.html",
            form=form,
            remaining_codes=service.remaining_recovery_codes(current_user),
        )
    return _render_setup(service, form)


@auth_bp.route("/two-factor/enable", methods=["POST"])
@login_required
def enable_two_factor():
    service = TwoFactorService()
    form = TwoFactorCodeForm()
    if current_user.two_factor_enabled:
        return redirect(url_for("auth.two_factor"))
    if not form.validate_on_submit():
        return _render_setup(service, form), 200

    codes = service.enable(current_user, form.code.data)
    if codes is None:
        form.code.errors = ["Invalid authentication code"]
        return _render_setup(service, form), 200
    return render_template("auth/two_factor_recovery_codes.html", codes=codes, just_enabled=True)


@auth_bp.route("/two-factor/disable", methods=["POST"])
@login_required
def disable_two_factor():
    service = TwoFactorService()
    form = TwoFactorCodeForm()
    if not current_user.two_factor_enabled:
        return redirect(url_for("auth.two_factor"))
    if form.validate_on_submit() and service.disable(current_user, form.code.data):
        flash("Two-factor authentication disabled.", "success")
        return redirect(url_for("auth.two_factor"))
    return _render_manage_error(service, form, "disable")


@auth_bp.route("/two-factor/recovery-codes", methods=["POST"])
@login_required
def regenerate_recovery_codes():
    service = TwoFactorService()
    form = TwoFactorCodeForm()
    if not current_user.two_factor_enabled:
        return redirect(url_for("auth.two_factor"))
    codes = service.regenerate_recovery_codes(current_user, form.code.data) if form.validate_on_submit() else None
    if codes is None:
        return _render_manage_error(service, form, "regenerate")
    return render_template("auth/two_factor_recovery_codes.html", codes=codes, just_enabled=False)


def _pending_two_factor_user(pending):
    if not isinstance(pending, dict) or pending.get("expires_at", 0) < time.time():
        return None
    user = user_repository.get_by_id(pending.get("user_id"))
    if user is None or not user.two_factor_enabled:
        return None
    return user


def _render_setup(service: TwoFactorService, form: TwoFactorCodeForm):
    secret = service.start_setup(current_user)
    uri = service.provisioning_uri(current_user)
    return render_template(
        "auth/two_factor_setup.html",
        form=form,
        secret=secret,
        qr_code=service.qr_code_data_uri(uri),
    )


def _render_manage_error(service: TwoFactorService, form: TwoFactorCodeForm, action: str):
    return render_template(
        "auth/two_factor_manage.html",
        form=form,
        remaining_codes=service.remaining_recovery_codes(current_user),
        error_action=action,
        error="Invalid authentication code",
    )
