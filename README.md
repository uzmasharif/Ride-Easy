# Ride Easy – Pick & Drop Service

**Tagline:** *Your Journey, Our Responsibility.*  
**CEO:** Ehtisham  
**Emergency Contact:** `03554241097`

A complete, modular, production-ready Student Transportation Management System built with **Python Flask**, **PostgreSQL**, **SQLAlchemy ORM**, **Flask-Login**, **Flask-WTF (CSRF)**, **Bootstrap 5**, and **Chart.js**.

---

## Project Structure

```text
ride-easy/
├── app.py                  # Flask application factory, CLI commands, error handlers
├── config.py               # Environment-based configuration & PostgreSQL normalization
├── requirements.txt        # Python dependencies
├── Procfile                # Gunicorn startup for Render
├── render.yaml             # Render Web Service + PostgreSQL blueprint
├── auth/                   # Registration, Student Login, Admin Login, RBAC decorators
├── database/               # SQLAlchemy, LoginManager, CSRFProtect instances
├── models/                 # Admin, Student, Driver, Vehicle, Route, FeeRecord, Payment, etc.
├── routes/                 # Public, Student Portal, and Admin Portal blueprints
├── utilities/              # CNIC encryption/hashing, receipt validation, finance math, PDF/CSV exports
├── templates/              # Bootstrap 5 Jinja2 templates (Public, Student, Admin, Errors)
├── static/                 # Official logo (ride-easy-logo.webp), transport SVGs, CSS, JS
├── uploads/receipts/       # Protected receipt uploads (never exposed under static/)
└── tests/                  # Automated end-to-end pytest suite
```

---

## Local Setup Instructions

### 1. Create Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your PostgreSQL connection string and a strong `SECRET_KEY`:
```env
FLASK_ENV=development
SECRET_KEY=replace-with-a-random-64-char-secret
DATABASE_URL=postgresql://postgres:yourpassword@localhost:5432/ride_easy_db
```
> **Note:** If `DATABASE_URL` is omitted locally, the app falls back to a local SQLite database (`database/ride_easy_dev.db`) for quick testing, while production uses PostgreSQL.

### 3. Initialize Database & Create Admin Account
No public admin registration exists. Create your authorized Admin account securely via CLI:
```bash
flask --app app init-db
flask --app app create-admin
```
You will be prompted for:
- **Admin Name**
- **Admin CNIC** (13 digits)
- **Password** (minimum 8 characters)

Optional: seed sample fleet/routes for quick preview:
```bash
flask --app app seed-routes
```

### 4. Run the Application
```bash
flask --app app run --debug
```

---

## Running Automated Tests
```bash
pytest -v
```

---

## Deployment on Render with PostgreSQL

1. Push this repository to **GitHub** (ensure `.env` and `uploads/` are ignored via `.gitignore`).
2. In **Render Dashboard**, create a **New Blueprint** pointing to the repository (using `render.yaml`), **or** manually create:
   - A **PostgreSQL** database service.
   - A **Web Service** connected to your repo:
     - **Build Command:** `pip install -r requirements.txt`
     - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120`
3. Set Environment Variables on the Render Web Service:
   - `SECRET_KEY`: strong random secret key
   - `DATABASE_URL`: Internal Database URL from your Render PostgreSQL instance
   - `FLASK_ENV`: `production`
4. Open the Render Web Service **Shell** once deployed and run:
   ```bash
   flask --app app init-db
   flask --app app create-admin
   ```
5. Access `/admin/login` and sign in with your Admin Name, CNIC, and Password.
