import logging
import os
import re
import secrets
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import cloudinary.exceptions
import pymupdf
import pytesseract
import requests
from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFError
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, or_
from werkzeug.utils import secure_filename

from achievex.config import Config
from achievex.extensions import csrf, db, login_manager
from achievex.models import Achievement, User
from achievex.services.cloudinary_storage import (
    StorageNotConfiguredError,
    configure_storage,
    delete_asset,
    signed_asset_url,
    upload_certificate,
)
from achievex.services.ocr import CATEGORIES, extract_metadata, extract_text

ALLOWED_FORMATS = {"pdf", "jpg", "jpeg", "png"}
MAX_SKILLS = 12
MAX_IMAGE_PIXELS = 25_000_000
MAX_PDF_PAGE_AREA = 5_000_000


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    secret_key = app.config.get("SECRET_KEY")
    if os.getenv("APP_ENV", "development").lower() == "production" and (
        not secret_key
        or len(secret_key) < 32
        or secret_key in {
            "replace-with-a-long-random-secret",
        }
    ):
        raise RuntimeError("Set a unique SECRET_KEY of at least 32 characters before production.")
    if not secret_key:
        app.config["SECRET_KEY"] = secrets.token_hex(32)
    app.logger.setLevel(logging.INFO)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "info"
    app.extensions["achievex_cloudinary_configured"] = configure_storage(app)

    with app.app_context():
        db.create_all()

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        flash("That form expired. Please try again.", "error")
        destination = "dashboard" if current_user.is_authenticated else "auth"
        return redirect(url_for(destination)), 400

    @app.errorhandler(413)
    def handle_too_large(_error):
        flash("That file is too large. Choose a file smaller than 16 MB.", "error")
        return redirect(url_for("upload"))

    @app.errorhandler(404)
    def handle_not_found(_error):
        return render_template("error.html", code=404, message="We couldn’t find that page or achievement."), 404

    @app.errorhandler(502)
    def handle_storage_unavailable(_error):
        return render_template(
            "error.html",
            code=502,
            message="The certificate file is temporarily unavailable. Please try again in a moment.",
        ), 502

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    def owned_achievement(achievement_id):
        achievement = Achievement.query.filter_by(
            id=achievement_id,
            user_id=current_user.id,
        ).first()
        if achievement is None:
            abort(404)
        return achievement

    def pending_upload():
        pending = session.get("pending_upload")
        if not pending or pending.get("user_id") != current_user.id:
            return None
        return pending

    def normalize_skills(value):
        entries = value if isinstance(value, list) else value.split(",")
        result = []
        seen = set()
        for entry in entries:
            skill = re.sub(r"\s+", " ", entry).strip()
            normalized = skill.casefold()
            if skill and len(skill) <= 32 and normalized not in seen:
                seen.add(normalized)
                result.append(skill)
            if len(result) == MAX_SKILLS:
                break
        return result

    def parse_achievement_form():
        title = request.form.get("title", "").strip()
        if not title or len(title) > 160:
            raise ValueError("Add a title of 1–160 characters.")

        category = request.form.get("category", "Other")
        if category not in CATEGORIES:
            raise ValueError("Choose a valid achievement category.")

        issue_date_raw = request.form.get("issue_date", "").strip()
        try:
            issue_date = date.fromisoformat(issue_date_raw) if issue_date_raw else None
        except ValueError as exc:
            raise ValueError("Enter a valid issue date.") from exc

        organization = request.form.get("organization", "").strip()
        student_name = request.form.get("student_name", "").strip()
        certificate_id = request.form.get("certificate_id", "").strip()
        if len(organization) > 160 or len(student_name) > 120 or len(certificate_id) > 100:
            raise ValueError("One or more fields exceed their maximum length.")

        verification_url = request.form.get("verification_url", "").strip()
        if verification_url:
            parsed_url = urlparse(verification_url)
            if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
                raise ValueError("Use a valid http or https verification link.")
            if len(verification_url) > 500:
                raise ValueError("The verification link is too long.")

        return {
            "title": title,
            "student_name": student_name or None,
            "organization": organization or None,
            "issue_date": issue_date,
            "category": category,
            "certificate_id": certificate_id or None,
            "verification_url": verification_url or None,
            "skills": normalize_skills(request.form.get("skills", "")),
        }

    @app.route("/")
    def home():
        return render_template("landing.html")

    @app.route("/auth", methods=["GET"])
    def auth():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))
        return render_template("auth.html")

    @app.route("/register", methods=["POST"])
    def register():
        username = request.form.get("username", "").strip().lower()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not re.fullmatch(r"[a-z0-9_.-]{3,40}", username):
            flash("Use 3–40 letters, numbers, dots, dashes or underscores for your username.", "error")
            return redirect(url_for("auth", mode="register"))
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
            flash("Enter a valid email address.", "error")
            return redirect(url_for("auth", mode="register"))
        if len(password) < 10 or len(password) > 128:
            flash("Your password must be between 10 and 128 characters.", "error")
            return redirect(url_for("auth", mode="register"))
        if User.query.filter(
            or_(func.lower(User.username) == username, func.lower(User.email) == email)
        ).first():
            flash("That username or email is already in use.", "error")
            return redirect(url_for("auth", mode="register"))

        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash("Your AchieveX account is ready. Let’s get started!", "success")
        return redirect(url_for("dashboard"))

    @app.route("/login", methods=["POST"])
    def login():
        identity = request.form.get("identity", "").strip().lower()
        password = request.form.get("password", "")
        if len(password) > 128:
            flash("We couldn't sign you in with those details.", "error")
            return redirect(url_for("auth", mode="login"))
        user = User.query.filter(
            or_(func.lower(User.username) == identity, func.lower(User.email) == identity)
        ).first()
        if user is None or not user.check_password(password):
            flash("We couldn't sign you in with those details.", "error")
            return redirect(url_for("auth", mode="login"))
        login_user(user)
        flash(f"Welcome back, {user.username}!", "success")
        return redirect(url_for("dashboard"))

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        pending = pending_upload()
        if pending:
            try:
                result = delete_asset(pending["public_id"], pending["resource_type"])
            except cloudinary.exceptions.Error:
                app.logger.exception("Cloudinary cleanup failed during logout.")
                flash("Your unfinished upload is still saved securely. Sign in again to review or discard it.", "info")
            else:
                if result.get("result") in {"ok", "not found"}:
                    session.pop("pending_upload", None)
                else:
                    app.logger.error("Cloudinary did not confirm cleanup during logout.")
                    flash("Your unfinished upload is still saved securely. Sign in again to review or discard it.", "info")
        logout_user()
        flash("You’ve been signed out.", "info")
        return redirect(url_for("home"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        achievements = current_user.achievements
        total = achievements.count()
        category_counts = {
            category: achievements.filter_by(category=category).count()
            for category in CATEGORIES[:-1]
        }
        recent = achievements.order_by(Achievement.created_at.desc()).limit(5).all()
        return render_template(
            "dashboard.html",
            total=total,
            category_counts=category_counts,
            recent=recent,
        )

    @app.route("/achievements")
    @login_required
    def achievements():
        query = current_user.achievements
        term = request.args.get("q", "").strip()[:100]
        category = request.args.get("category", "").strip()
        year = request.args.get("year", "").strip()
        organization = request.args.get("organization", "").strip()[:100]
        if term:
            pattern = f"%{term}%"
            query = query.filter(
                or_(
                    Achievement.title.ilike(pattern),
                    Achievement.organization.ilike(pattern),
                    Achievement.category.ilike(pattern),
                    Achievement.skills.cast(db.String).ilike(pattern),
                )
            )
        if category in CATEGORIES:
            query = query.filter_by(category=category)
        if year.isdigit() and len(year) == 4:
            query = query.filter(db.extract("year", Achievement.issue_date) == int(year))
        else:
            year = ""
        if organization:
            query = query.filter(Achievement.organization.ilike(f"%{organization}%"))
        items = query.order_by(Achievement.created_at.desc()).all()
        years = [
            int(row[0])
            for row in current_user.achievements.with_entities(
                db.extract("year", Achievement.issue_date).label("year")
            )
            .filter(Achievement.issue_date.isnot(None))
            .distinct()
            .order_by("year")
            .all()
            if row[0] is not None
        ]
        organizations = [
            row[0]
            for row in current_user.achievements.with_entities(Achievement.organization)
            .filter(Achievement.organization.isnot(None), Achievement.organization != "")
            .distinct()
            .order_by(Achievement.organization)
            .all()
        ]
        return render_template(
            "achievements.html",
            items=items,
            categories=CATEGORIES,
            term=term,
            selected_category=category,
            selected_year=year,
            selected_organization=organization,
            years=years,
            organizations=organizations,
        )

    @app.route("/achievements/<int:achievement_id>")
    @login_required
    def achievement_detail(achievement_id):
        item = owned_achievement(achievement_id)
        return render_template(
            "achievement_detail.html",
            item=item,
        )

    @app.route("/achievements/<int:achievement_id>/file")
    @login_required
    def achievement_file(achievement_id):
        item = owned_achievement(achievement_id)
        asset_url = signed_asset_url(
            item.cloudinary_public_id,
            item.resource_type,
            item.file_format,
        )
        try:
            response = requests.get(asset_url, timeout=(5, 60))
            response.raise_for_status()
        except requests.exceptions.RequestException:
            app.logger.exception("Cloudinary file delivery failed for achievement %s", item.id)
            abort(502)
        content_type = "application/pdf" if item.file_format == "pdf" else f"image/{'jpeg' if item.file_format == 'jpg' else 'png'}"
        disposition = "attachment" if request.args.get("download") == "1" else "inline"
        return Response(
            response.content,
            content_type=content_type,
            headers={
                "Content-Disposition": f'{disposition}; filename="{item.original_filename}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.route("/achievements/<int:achievement_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_achievement(achievement_id):
        item = owned_achievement(achievement_id)
        if request.method == "POST":
            try:
                values = parse_achievement_form()
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("edit_achievement.html", item=item, categories=CATEGORIES)
            for key, value in values.items():
                setattr(item, key, value)
            db.session.commit()
            flash("Achievement details updated.", "success")
            return redirect(url_for("achievement_detail", achievement_id=item.id))
        return render_template("edit_achievement.html", item=item, categories=CATEGORIES)

    @app.route("/achievements/<int:achievement_id>/delete", methods=["POST"])
    @login_required
    def delete_achievement(achievement_id):
        item = owned_achievement(achievement_id)
        try:
            result = delete_asset(item.cloudinary_public_id, item.resource_type)
        except cloudinary.exceptions.Error:
            app.logger.exception("Cloudinary deletion failed for achievement %s", item.id)
            flash("The certificate could not be removed from secure storage. Please try again.", "error")
            return redirect(url_for("achievement_detail", achievement_id=item.id))
        if result.get("result") not in {"ok", "not found"}:
            app.logger.error("Cloudinary returned an unexpected deletion result for achievement %s", item.id)
            flash("The certificate could not be removed from secure storage. Please try again.", "error")
            return redirect(url_for("achievement_detail", achievement_id=item.id))
        db.session.delete(item)
        db.session.commit()
        flash("Achievement deleted.", "success")
        return redirect(url_for("achievements"))

    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload():
        if pending_upload():
            flash("You have a certificate waiting for review.", "info")
            return redirect(url_for("confirm_upload"))
        if request.method == "GET":
            return render_template("upload.html", categories=CATEGORIES)

        file = request.files.get("certificate")
        if not file or not file.filename:
            flash("Choose a PDF, JPG or PNG certificate to upload.", "error")
            return redirect(url_for("upload"))
        filename = secure_filename(file.filename)
        file_format = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if file_format not in ALLOWED_FORMATS:
            flash("Only PDF, JPG and PNG files are supported.", "error")
            return redirect(url_for("upload"))
        file_format = "jpg" if file_format == "jpeg" else file_format
        try:
            file.stream.seek(0)
            if file_format == "pdf":
                if not file.stream.read(5).startswith(b"%PDF-"):
                    raise ValueError("This file does not look like a valid PDF.")
                file.stream.seek(0)
                with pymupdf.open(stream=file.stream.read(), filetype="pdf") as document:
                    if document.page_count > 30:
                        raise ValueError("This PDF has too many pages.")
                    for page in document:
                        if page.rect.width * page.rect.height > MAX_PDF_PAGE_AREA:
                            raise ValueError("This PDF has a page that is too large to process.")
            else:
                with Image.open(file.stream) as image:
                    if image.width * image.height > MAX_IMAGE_PIXELS:
                        raise ValueError("This image is too large to process.")
                    image.verify()
                file.stream.seek(0)
        except (
            ValueError,
            pymupdf.FileDataError,
            Image.DecompressionBombError,
            UnidentifiedImageError,
            OSError,
        ):
            flash("We couldn’t read that file. Please choose a valid PDF, JPG or PNG.", "error")
            return redirect(url_for("upload"))
        file.stream.seek(0)

        try:
            stored = upload_certificate(
                file,
                current_user.id,
                file_format,
                app.extensions["achievex_cloudinary_configured"],
            )
        except StorageNotConfiguredError:
            app.logger.error("Certificate upload attempted before Cloudinary was configured.")
            flash("Secure file storage is not configured yet. Add the Cloudinary settings and try again.", "error")
            return redirect(url_for("upload"))
        except cloudinary.exceptions.Error:
            app.logger.exception("Cloudinary upload failed for user %s", current_user.id)
            flash("The certificate could not be uploaded to secure storage. Please try again.", "error")
            return redirect(url_for("upload"))

        try:
            text = extract_text(file.stream, file_format, app.config.get("TESSERACT_CMD"))
            extracted = extract_metadata(text, filename)
            ocr_status = "Text extracted. Review every field before saving."
        except (
            pytesseract.TesseractNotFoundError,
            pytesseract.TesseractError,
            RuntimeError,
            pymupdf.FileDataError,
            UnidentifiedImageError,
            OSError,
        ):
            app.logger.info("OCR was unavailable or failed for upload %s", filename, exc_info=True)
            extracted = extract_metadata("", filename)
            ocr_status = "Text extraction wasn’t available. Add or correct the details below."

        session["pending_upload"] = {
            **stored,
            "filename": filename,
            "user_id": current_user.id,
            "metadata": extracted,
            "ocr_status": ocr_status,
        }
        return redirect(url_for("confirm_upload"))

    @app.route("/upload/confirm", methods=["GET", "POST"])
    @login_required
    def confirm_upload():
        pending = pending_upload()
        if not pending:
            flash("Upload a certificate before confirming its details.", "info")
            return redirect(url_for("upload"))
        if request.method == "GET":
            return render_template(
                "confirm_upload.html",
                pending=pending,
                categories=CATEGORIES,
            )
        try:
            values = parse_achievement_form()
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template(
                "confirm_upload.html",
                pending=pending,
                categories=CATEGORIES,
            )
        item = Achievement(
            user_id=current_user.id,
            **values,
            file_url=pending["secure_url"],
            cloudinary_public_id=pending["public_id"],
            resource_type=pending["resource_type"],
            file_format=pending["file_format"],
            original_filename=pending["filename"],
        )
        db.session.add(item)
        db.session.commit()
        session.pop("pending_upload", None)
        flash("Your achievement is saved and ready to organize.", "success")
        return redirect(url_for("achievement_detail", achievement_id=item.id))

    @app.route("/upload/discard", methods=["POST"])
    @login_required
    def discard_upload():
        pending = pending_upload()
        if pending:
            try:
                result = delete_asset(pending["public_id"], pending["resource_type"])
            except cloudinary.exceptions.Error:
                app.logger.exception("Cloudinary cleanup failed for pending upload.")
                flash("The upload could not be removed from secure storage. Please retry.", "error")
                return redirect(url_for("confirm_upload"))
            if result.get("result") not in {"ok", "not found"}:
                app.logger.error("Cloudinary returned an unexpected deletion result for pending upload.")
                flash("The upload could not be removed from secure storage. Please retry.", "error")
                return redirect(url_for("confirm_upload"))
            session.pop("pending_upload", None)
        flash("Pending upload discarded.", "info")
        return redirect(url_for("upload"))

    @app.route("/upload/preview")
    @login_required
    def pending_upload_preview():
        pending = pending_upload()
        if not pending:
            abort(404)
        asset_url = signed_asset_url(
            pending["public_id"],
            pending["resource_type"],
            pending["file_format"],
        )
        try:
            response = requests.get(asset_url, timeout=(5, 60))
            response.raise_for_status()
        except requests.exceptions.RequestException:
            app.logger.exception("Cloudinary preview delivery failed for pending upload.")
            abort(502)
        content_type = "application/pdf" if pending["file_format"] == "pdf" else f"image/{'jpeg' if pending['file_format'] == 'jpg' else 'png'}"
        return Response(
            response.content,
            content_type=content_type,
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.route("/insights")
    @login_required
    def insights():
        category_rows = (
            current_user.achievements.with_entities(
                Achievement.category,
                func.count(Achievement.id),
            )
            .group_by(Achievement.category)
            .order_by(func.count(Achievement.id).desc())
            .all()
        )
        year_rows = (
            current_user.achievements.with_entities(
                db.extract("year", Achievement.issue_date).label("year"),
                func.count(Achievement.id),
            )
            .filter(Achievement.issue_date.isnot(None))
            .group_by("year")
            .order_by("year")
            .all()
        )
        max_year_count = max((count for _, count in year_rows), default=1)
        skill_counts = {}
        for item in current_user.achievements.all():
            for skill in item.skills or []:
                skill_counts[skill] = skill_counts.get(skill, 0) + 1
        top_skills = sorted(skill_counts.items(), key=lambda pair: pair[1], reverse=True)[:8]
        return render_template(
            "insights.html",
            category_rows=category_rows,
            year_rows=year_rows,
            max_year_count=max_year_count,
            top_skills=top_skills,
            total=current_user.achievements.count(),
        )

    @app.route("/settings", methods=["GET", "POST"])
    @login_required
    def settings():
        if request.method == "POST":
            action = request.form.get("action")
            if action == "profile":
                username = request.form.get("username", "").strip().lower()
                email = request.form.get("email", "").strip().lower()
                if not re.fullmatch(r"[a-z0-9_.-]{3,40}", username):
                    flash("Use 3–40 letters, numbers, dots, dashes or underscores for your username.", "error")
                    return redirect(url_for("settings"))
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
                    flash("Enter a valid email address.", "error")
                    return redirect(url_for("settings"))
                duplicate = User.query.filter(
                    User.id != current_user.id,
                    or_(func.lower(User.username) == username, func.lower(User.email) == email),
                ).first()
                if duplicate:
                    flash("That username or email is already in use.", "error")
                    return redirect(url_for("settings"))
                current_user.username = username
                current_user.email = email
                db.session.commit()
                flash("Your profile has been updated.", "success")
            elif action == "password":
                current_password = request.form.get("current_password", "")
                new_password = request.form.get("new_password", "")
                if not current_user.check_password(current_password):
                    flash("Your current password doesn’t match.", "error")
                elif len(new_password) < 10 or len(new_password) > 128:
                    flash("Your new password must be between 10 and 128 characters.", "error")
                else:
                    current_user.set_password(new_password)
                    db.session.commit()
                    flash("Your password has been changed.", "success")
            else:
                abort(400)
            return redirect(url_for("settings"))
        return render_template("settings.html")

    return app
