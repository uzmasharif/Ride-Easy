import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _normalize_database_url(url: str | None) -> str:
    """Normalize DATABASE_URL for SQLAlchemy (Render uses postgres://)."""
    if url:
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql://", 1)
        return url
    db_dir = os.path.join(BASE_DIR, "database")
    os.makedirs(db_dir, exist_ok=True)
    return f"sqlite:///{os.path.join(db_dir, 'ride_easy_dev.db')}"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-ride-easy-change-in-production-9f4c2a"
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    # Security & Sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("FLASK_ENV") == "production"
    REMEMBER_COOKIE_HTTPONLY = True
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # File Uploads (stored outside static/ to prevent unauthorized public access)
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads", "receipts")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB
    ALLOWED_RECEIPT_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}

    # Official Business Constants
    BUSINESS_NAME = "Ride Easy"
    BRAND_IDENTITY = "Ride Easy – Pick & Drop Service"
    TAGLINE = "Your Journey, Our Responsibility."
    CEO_NAME = "Ehtisham"
    EMERGENCY_CONTACT = "03554241097"


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SESSION_COOKIE_SECURE = False
