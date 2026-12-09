from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from utilities.security import hash_cnic, mask_cnic, verify_cnic_hash


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Admin(UserMixin, db.Model):
    """Authorized administrator account (no public registration)."""

    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False, index=True)
    cnic_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    cnic_masked = db.Column(db.String(32), nullable=False)
    role = db.Column(db.String(40), nullable=False, default="superadmin")
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    @property
    def is_admin(self) -> bool:
        return True

    def get_id(self) -> str:
        return f"admin:{self.id}"

    def set_cnic(self, raw_cnic: str) -> None:
        self.cnic_hash = hash_cnic(raw_cnic)
        self.cnic_masked = mask_cnic(raw_cnic)

    def check_cnic(self, raw_cnic: str) -> bool:
        return verify_cnic_hash(raw_cnic, self.cnic_hash)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<Admin {self.name}>"
