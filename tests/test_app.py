import unittest
from datetime import date
from io import BytesIO
from unittest.mock import patch

from achievex.app import create_app
from achievex.extensions import db
from achievex.models import Achievement, User
from achievex.services.ocr import extract_metadata
from PIL import Image


class AchieveXTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.client = self.app.test_client()
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def add_user(self, username, email):
        user = User(username=username, email=email)
        user.set_password("long-test-password")
        db.session.add(user)
        db.session.commit()
        return user

    def add_achievement(self, user, title, skills=None):
        item = Achievement(
            user_id=user.id,
            title=title,
            organization="Open Learning Lab",
            issue_date=date(2025, 3, 10),
            category="Certification",
            skills=skills or [],
            file_url="https://example.invalid/private-file",
            cloudinary_public_id=f"achievex/{user.id}/{title.lower().replace(' ', '-')}",
            resource_type="image",
            file_format="png",
            original_filename="certificate.png",
        )
        db.session.add(item)
        db.session.commit()
        return item

    def login(self, identity, password="long-test-password"):
        return self.client.post(
            "/login",
            data={"identity": identity, "password": password},
            follow_redirects=True,
        )

    def test_registration_hashes_password_and_signs_in(self):
        response = self.client.post(
            "/register",
            data={
                "username": "alex.student",
                "email": "alex@example.com",
                "password": "a-secure-test-password",
            },
            follow_redirects=True,
        )
        user = User.query.filter_by(username="alex.student").one()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Welcome back", response.data)
        self.assertNotEqual(user.password_hash, "a-secure-test-password")
        self.assertTrue(user.check_password("a-secure-test-password"))

    def test_login_accepts_email_or_username_and_rejects_bad_password(self):
        self.add_user("sam", "sam@example.com")
        response = self.login("sam@example.com")
        self.assertIn(b"Dashboard", response.data)
        self.client.post("/logout")
        rejected = self.login("sam", "wrong-password")
        self.assertIn(b"couldn&#39;t sign you in", rejected.data)

    def test_achievement_records_and_detail_are_isolated_by_owner(self):
        owner = self.add_user("owner", "owner@example.com")
        other = self.add_user("other", "other@example.com")
        item = self.add_achievement(owner, "Python foundations", ["Python"])

        self.login("other")
        self.assertEqual(self.client.get(f"/achievements/{item.id}").status_code, 404)
        response = self.client.get("/achievements?q=Python")
        self.assertNotIn(b"Python foundations", response.data)
        self.assertNotIn(b"Python foundations", self.client.get("/dashboard").data)
        self.assertEqual(other.achievements.count(), 0)

    def test_search_finds_skill_and_filters_category(self):
        user = self.add_user("searcher", "searcher@example.com")
        self.add_achievement(user, "Cloud learning path", ["Python", "Cloud"])
        self.login("searcher")
        response = self.client.get("/achievements?q=Python&category=Certification")
        self.assertIn(b"Cloud learning path", response.data)
        self.assertIn(b"Python", response.data)
        self.assertNotIn(b"No matches just yet", response.data)
        filtered = self.client.get(
            "/achievements?q=Python&category=Certification&year=2025&organization=Open+Learning+Lab"
        )
        self.assertIn(b"Cloud learning path", filtered.data)
        self.assertIn(b"By category", self.client.get("/insights").data)

    def test_edit_validates_and_updates_owned_achievement(self):
        user = self.add_user("editor", "editor@example.com")
        item = self.add_achievement(user, "Original title")
        self.login("editor")
        response = self.client.post(
            f"/achievements/{item.id}/edit",
            data={
                "title": "Updated achievement",
                "student_name": "Alex",
                "organization": "Learning Lab",
                "issue_date": "2025-03-10",
                "category": "Course",
                "certificate_id": "CERT-12345",
                "verification_url": "https://example.com/verify",
                "skills": "Python, Web Development",
            },
            follow_redirects=True,
        )
        updated = db.session.get(Achievement, item.id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(updated.title, "Updated achievement")
        self.assertEqual(updated.skills, ["Python", "Web Development"])
        self.assertEqual(updated.category, "Course")

    def test_ocr_metadata_suggestions_are_editable_values(self):
        metadata = extract_metadata(
            "Certificate of Completion\nAwarded to Jordan Lee\n"
            "Python and Web Development\nIssued by Example Academy\n"
            "March 12, 2025\nCertificate ID: AX-2025-1234",
            "scan.png",
        )
        self.assertEqual(metadata["student_name"], "Jordan Lee")
        self.assertEqual(metadata["organization"], "Example Academy")
        self.assertEqual(metadata["issue_date"], "2025-03-12")
        self.assertEqual(metadata["certificate_id"], "AX-2025-1234")
        self.assertIn("Python", metadata["skills"])
        self.assertEqual(metadata["category"], "Certification")

    def test_primary_pages_render_for_signed_in_user(self):
        self.add_user("reader", "reader@example.com")
        self.login("reader")
        for path in ("/dashboard", "/achievements", "/upload", "/insights", "/settings"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_valid_image_upload_requires_cloudinary_configuration(self):
        self.add_user("uploader", "uploader@example.com")
        self.login("uploader")
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), "white").save(image_buffer, format="PNG")
        image_buffer.seek(0)
        response = self.client.post(
            "/upload",
            data={"certificate": (image_buffer, "award.png")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn(b"Secure file storage is not configured", response.data)
        self.assertEqual(Achievement.query.count(), 0)

    def test_csrf_rejects_authentication_posts_without_token(self):
        self.app.config["WTF_CSRF_ENABLED"] = True
        response = self.client.post(
            "/register",
            data={
                "username": "blocked",
                "email": "blocked@example.com",
                "password": "a-secure-test-password",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.query.count(), 0)

    def test_production_rejects_missing_or_example_secret(self):
        with patch.dict("os.environ", {"APP_ENV": "production"}):
            with self.assertRaises(RuntimeError):
                create_app(
                    {
                        "SECRET_KEY": "replace-with-a-long-random-secret",
                        "SQLALCHEMY_DATABASE_URI": "sqlite://",
                    }
                )

    def test_pending_upload_confirmation_page_renders(self):
        user = self.add_user("reviewer", "reviewer@example.com")
        self.login("reviewer")
        with self.client.session_transaction() as browser_session:
            browser_session["pending_upload"] = {
                "user_id": user.id,
                "public_id": "achievex/1/pending",
                "secure_url": "https://example.invalid/private-file",
                "resource_type": "image",
                "file_format": "png",
                "filename": "award.png",
                "metadata": {
                    "title": "Project award",
                    "student_name": "",
                    "organization": "",
                    "issue_date": "",
                    "certificate_id": "",
                    "skills": [],
                    "category": "Other",
                },
                "ocr_status": "Text extraction wasn’t available.",
            }
        response = self.client.get("/upload/confirm")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Review your details", response.data)
        self.assertIn(b"Project award", response.data)


if __name__ == "__main__":
    unittest.main()
