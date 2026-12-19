# AchieveX

**Capture. Organize. Achieve.**

AchieveX is a student-focused certificate and achievement manager. Each account has a private collection, with searchable categories and skill tags, editable OCR suggestions, and original files stored as authenticated Cloudinary assets.

## What’s included

- Responsive landing, sign-in, dashboard, collection, upload, details, insights, and settings pages.
- Password-hashed registration and login with session-based authentication and CSRF protection.
- MySQL-backed `users` and `achievements` tables, created from the SQLAlchemy models when the app starts. A local SQLite fallback is used only when `DATABASE_URL` is unset.
- Private Cloudinary storage for PDF, JPG, and PNG certificates. The app checks record ownership before it proxies a private preview or download.
- OCR suggestions using Tesseract. Text-based PDFs are read directly; scanned PDF pages and images use Tesseract. Every suggestion can be reviewed and edited before it is saved.
- Search by title, organization, category, or skill, with category, issue year, and organization filters.

## Requirements

- Python 3.10 or newer
- MySQL 8 (recommended for the configured application database), or SQLite for a quick local preview
- A Cloudinary account for certificate uploads
- Tesseract OCR for image/scanned-PDF text extraction

The app remains usable for manual entry when Tesseract is missing. Cloudinary credentials are required to upload and manage original files.

## Run locally in VS Code

1. Open this folder in VS Code and create a virtual environment in the integrated terminal:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. Copy the environment template and edit `.env`:

   ```powershell
   Copy-Item .env.example .env
   ```

   Set `SECRET_KEY` to a long random value and add your Cloudinary credentials. To explore the UI before setting up MySQL, change `DATABASE_URL` to `sqlite:///achievex.db`. For the full MySQL setup, continue with the next step.

3. To use MySQL, create a database and user, then set the matching connection URL:

   ```sql
   CREATE DATABASE achievex CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE USER 'achievex_user'@'localhost' IDENTIFIED BY 'use-a-strong-local-password';
   GRANT ALL PRIVILEGES ON achievex.* TO 'achievex_user'@'localhost';
   ```

   In `.env`, set `DATABASE_URL` to:

   ```text
   mysql+pymysql://achievex_user:your-password@localhost:3306/achievex?charset=utf8mb4
   ```

   URL-encode special characters in the database username or password.

4. Install Tesseract OCR for your operating system. On Windows, set `TESSERACT_CMD` to the installed `tesseract.exe` path (the example uses the common default location). Restart the terminal after installation if needed.

5. Start AchieveX:

   ```powershell
   python run.py
   ```

   Open `http://127.0.0.1:5000`. The first run creates the database tables automatically.

## Cloudinary setup

Create a Cloudinary account and set all three values in `.env`:

```text
CLOUDINARY_CLOUD_NAME=your-cloud-name
CLOUDINARY_API_KEY=your-api-key
CLOUDINARY_API_SECRET=your-api-secret
```

AchieveX uploads assets using Cloudinary's `authenticated` delivery type. The database stores the asset URL and public identifier; file previews and downloads are authorized by the signed-in app session and are proxied through an ownership-checked route. Never commit `.env` or paste real credentials into source code.

## Deploying

- Set a unique `SECRET_KEY` (at least 32 characters), `DATABASE_URL`, and all Cloudinary variables in the hosting provider's secret/environment settings.
- Set `APP_ENV=production`; the app refuses to start with a missing or example secret in production.
- Use a managed MySQL database, set `SESSION_COOKIE_SECURE=true`, and serve the app only behind HTTPS.
- Run with a production WSGI server (for example, `gunicorn 'achievex.app:create_app()'` on Linux). Do not use Flask's development server or enable debug mode in production.
- Configure Tesseract on the server if scanned-file OCR is needed. The OCR path is optional; users can always correct details manually.
- Back up the MySQL database and Cloudinary assets according to your deployment's retention policy.

## Project layout

```text
achievex/
├── app.py                     # Flask routes and application factory
├── config.py                  # Environment-based configuration
├── extensions.py              # Database, login, and CSRF extensions
├── models.py                  # User and achievement tables
├── services/
│   ├── cloudinary_storage.py  # Private file upload, delivery, and deletion
│   └── ocr.py                 # OCR and editable metadata suggestions
├── templates/                 # Jinja HTML pages
└── static/
    ├── css/style.css
    └── js/app.js
run.py                         # Local development entry point
```

## Run the tests

```powershell
python -m unittest discover -s tests -v
```

The automated tests use an isolated in-memory SQLite database and do not require Cloudinary credentials or a Tesseract installation.
