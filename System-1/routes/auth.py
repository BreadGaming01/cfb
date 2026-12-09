"""Authentication, registration, profile and password reset."""

from __future__ import annotations

import re

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import generate_password_hash

from models import PasswordResetToken, User
from utils.db import db
from utils.email_sender import send_password_changed_email, send_password_reset_email, send_welcome_email
from utils.security import (
    UploadError,
    audit,
    rate_limit,
    safe_redirect_target,
    save_upload,
    validate_csrf,
)

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_ .-]{3,40}$")


@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit("login", limit=10, window_seconds=300, by_user=False)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("admin.admin_dashboard" if current_user.is_admin else "dashboard"))

    next_url = safe_redirect_target(request.args.get("next") or request.form.get("next"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not email or not password:
            flash("Please enter both email and password", "error")
            return render_template("auth/login.html", next=next_url)

        user = User.get_by_email(email)
        if user and user.check_password(password):
            if not user.can_login:
                audit("login_blocked_inactive", target=user.id,
                      status=user.account_status)
                flash("This account is frozen or inactive. Contact an administrator.", "error")
                return render_template("auth/login.html", next=next_url)
            session.clear()
            login_user(user, remember=True)
            session.permanent = True
            audit("login_success", target=user.id)
            flash("Successfully logged in!", "success")
            if user.must_change_password and not user.is_admin:
                flash("Your account uses a temporary password. Please set a new password.", "warning")
                return redirect(url_for("auth.profile"))
            if next_url:
                return redirect(next_url)
            return redirect(url_for("admin.admin_dashboard" if user.is_admin else "dashboard"))

        audit("login_failed", target=email)
        flash("Invalid email or password", "error")

    return render_template("auth/login.html", next=next_url)


@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit("register", limit=5, window_seconds=600, by_user=False)
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or password
        dob = (request.form.get("dob") or "").strip()

        if not username or not email or not password:
            flash("Please fill in all required fields", "error")
            return render_template("auth/register.html")
        if not USERNAME_RE.match(username):
            flash("Username must be 3-40 characters (letters, numbers, spaces, . _ -)", "error")
            return render_template("auth/register.html")
        if not EMAIL_RE.match(email):
            flash("Please enter a valid email address", "error")
            return render_template("auth/register.html")
        if len(password) < 8:
            flash("Password must be at least 8 characters long", "error")
            return render_template("auth/register.html")
        if password != confirm:
            flash("Passwords do not match", "error")
            return render_template("auth/register.html")
        if User.get_by_email(email):
            flash("Email already registered", "error")
            return render_template("auth/register.html")
        if User.get_by_username(username):
            flash("Username already taken", "error")
            return render_template("auth/register.html")

        profile_photo = None
        file = request.files.get("profile_photo")
        if file and file.filename:
            try:
                profile_photo = save_upload(file, "profile_photos")
            except UploadError as exc:
                flash(str(exc), "error")
                return render_template("auth/register.html")

        try:
            user = User.create(username=username, email=email, password=password, dob=dob, profile_photo=profile_photo)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("auth/register.html")

        send_welcome_email(
            user_email=user.email,
            username=user.username,
            account_number=user.account_number,
            cif_number=user.cif_number,
            ifsc_code=user.ifsc_code,
        )
        audit("user_registered", target=user.id, username=user.username)
        flash("Registration successful! You can now log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        dob = request.form.get("dob") or ""
        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if username and not USERNAME_RE.match(username):
            flash("Username must be 3-40 characters (letters, numbers, spaces, . _ -)", "error")
            return redirect(url_for("auth.profile"))
        if email and not EMAIL_RE.match(email):
            flash("Please enter a valid email address", "error")
            return redirect(url_for("auth.profile"))
        if new_password:
            if len(new_password) < 8:
                flash("New password must be at least 8 characters long", "error")
                return redirect(url_for("auth.profile"))
            if new_password != confirm_password:
                flash("New passwords do not match", "error")
                return redirect(url_for("auth.profile"))
            if not current_password:
                flash("Enter your current password to set a new one", "error")
                return redirect(url_for("auth.profile"))

        profile_photo = current_user.profile_photo
        file = request.files.get("profile_photo")
        if file and file.filename:
            try:
                profile_photo = save_upload(file, "profile_photos")
            except UploadError as exc:
                flash(str(exc), "error")
                return redirect(url_for("auth.profile"))

        success, message = current_user.update_profile(
            username=username,
            email=email,
            dob=dob,
            profile_photo=profile_photo,
            current_password=current_password if new_password else None,
            new_password=new_password if new_password else None,
        )
        if success:
            audit("profile_updated", target=current_user.id)
            flash("Profile updated successfully", "success")
        else:
            flash(message, "error")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html")


@auth_bp.route("/logout", methods=["POST", "GET"])
@login_required
def logout():
    if (request.method == "POST"
            and current_app.config.get("CSRF_ENABLED", True)
            and not validate_csrf()):
        flash("Invalid logout request.", "error")
        return redirect(url_for("dashboard"))
    audit("logout", target=current_user.id)
    logout_user()
    session.clear()
    flash("Successfully logged out!", "success")
    response = redirect(url_for("auth.login"))
    # session.clear() removes Flask-Login's pending "clear remember" marker,
    # so expire the remember cookie explicitly.
    response.delete_cookie(
        current_app.config.get("REMEMBER_COOKIE_NAME", "cfb_remember"),
        path=current_app.config.get("REMEMBER_COOKIE_PATH", "/"),
        domain=current_app.config.get("REMEMBER_COOKIE_DOMAIN"),
        secure=current_app.config.get("REMEMBER_COOKIE_SECURE", False),
        httponly=current_app.config.get("REMEMBER_COOKIE_HTTPONLY", True),
        samesite=current_app.config.get("REMEMBER_COOKIE_SAMESITE"),
    )
    return response


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@rate_limit("forgot_password", limit=5, window_seconds=600, by_user=False)
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not email:
            flash("Please enter your email address", "error")
            return redirect(url_for("auth.forgot_password"))

        user = User.get_by_email(email)
        if user:
            try:
                PasswordResetToken.cleanup_expired()
                reset_token = PasswordResetToken.create(user.id)
                base_url = current_app.config["GET_BASE_URL"]()
                reset_path = url_for("auth.reset_password", token=reset_token.token)
                send_password_reset_email(user.email, user.username, f"{base_url}{reset_path}")
                audit("password_reset_requested", target=user.id)
            except Exception:
                current_app.logger.exception("Password reset email failed")

        flash("If an account with that email exists, a password reset link has been sent.", "info")
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    reset_token = PasswordResetToken.get_by_token(token)
    if not reset_token or not reset_token.is_valid():
        flash("This password reset link is invalid or has expired.", "error")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(new_password) < 8:
            flash("Password must be at least 8 characters long", "error")
            return redirect(url_for("auth.reset_password", token=token))
        if new_password != confirm_password:
            flash("Passwords do not match", "error")
            return redirect(url_for("auth.reset_password", token=token))

        user = reset_token.get_user()
        if not user:
            flash("User not found", "error")
            return redirect(url_for("auth.forgot_password"))

        with db.atomic() as data:
            stored_token = next((item for item in data.get("password_reset_tokens", [])
                                 if item.get("id") == reset_token.id), None)
            if stored_token is None or stored_token.get("used"):
                flash("This password reset link has already been used.", "error")
                return redirect(url_for("auth.forgot_password"))
            stored_user = next((item for item in data.get("users", [])
                                if item.get("id") == user.id), None)
            if stored_user is None:
                flash("User not found", "error")
                return redirect(url_for("auth.forgot_password"))
            stored_user["password_hash"] = generate_password_hash(new_password)
            stored_token["used"] = True

        try:
            send_password_changed_email(user.email, user.username)
        except Exception:
            current_app.logger.exception("Password change email failed")

        audit("password_reset_completed", target=user.id)
        flash("Your password has been reset successfully. You can now log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", token=token)
