from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from achievex.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(40), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    achievements = db.relationship(
        "Achievement",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Achievement(db.Model):
    __tablename__ = "achievements"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(160), nullable=False)
    student_name = db.Column(db.String(120), nullable=True)
    organization = db.Column(db.String(160), nullable=True, index=True)
    issue_date = db.Column(db.Date, nullable=True, index=True)
    category = db.Column(db.String(32), nullable=False, default="Other", index=True)
    certificate_id = db.Column(db.String(100), nullable=True)
    verification_url = db.Column(db.String(500), nullable=True)
    skills = db.Column(db.JSON, nullable=False, default=list)
    file_url = db.Column(db.String(1000), nullable=False)
    cloudinary_public_id = db.Column(db.String(255), nullable=False, unique=True)
    resource_type = db.Column(db.String(16), nullable=False, default="image")
    file_format = db.Column(db.String(12), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    user = db.relationship("User", back_populates="achievements")
