from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from database import db
from utilities.security import (
    decrypt_sensitive,
    encrypt_sensitive,
    format_cnic,
    hash_cnic,
    mask_cnic,
    normalize_cnic,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Student(UserMixin, db.Model):
    """Registered student profile and credentials."""

    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    registration_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(150), nullable=False, index=True)
    father_name = db.Column(db.String(150), nullable=False)
    cnic_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    cnic_masked = db.Column(db.String(32), nullable=False)
    cnic_encrypted = db.Column(db.Text, nullable=False)

    institution_name = db.Column(db.String(180), nullable=False, index=True)
    institution_type = db.Column(db.String(30), nullable=False)  # University, College, School
    department = db.Column(db.String(120), nullable=False)
    semester_class = db.Column(db.String(80), nullable=False)
    contact_number = db.Column(db.String(30), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    home_address = db.Column(db.Text, nullable=False)
    pickup_location = db.Column(db.String(180), nullable=False)
    destination = db.Column(db.String(180), nullable=False)
    preferred_plan = db.Column(db.String(30), nullable=False)  # Monthly, Semester

    password_hash = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="Pending", index=True)
    # Status values: Pending, Approved, Rejected, Suspended
    rejection_reason = db.Column(db.Text, nullable=True)
    account_active = db.Column("is_active", db.Boolean, nullable=False, default=False)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    application = db.relationship(
        "StudentApplication",
        back_populates="student",
        uselist=False,
        cascade="all, delete-orphan",
    )
    transport_assignment = db.relationship(
        "TransportAssignment",
        back_populates="student",
        uselist=False,
        cascade="all, delete-orphan",
    )
    fee_records = db.relationship(
        "FeeRecord",
        back_populates="student",
        order_by="FeeRecord.created_at.desc()",
        cascade="all, delete-orphan",
    )
    payments = db.relationship(
        "Payment",
        back_populates="student",
        order_by="Payment.payment_date.desc()",
        cascade="all, delete-orphan",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="student",
        order_by="Notification.created_at.desc()",
        cascade="all, delete-orphan",
    )
    complaints = db.relationship(
        "Complaint",
        back_populates="student",
        order_by="Complaint.created_at.desc()",
        cascade="all, delete-orphan",
    )

    @property
    def is_admin(self) -> bool:
        return False

    @property
    def is_active(self) -> bool:
        return bool(self.account_active and self.status == "Approved")

    def get_id(self) -> str:
        return f"student:{self.id}"

    def set_cnic(self, raw_cnic: str) -> None:
        formatted = format_cnic(normalize_cnic(raw_cnic))
        self.cnic_hash = hash_cnic(raw_cnic)
        self.cnic_masked = mask_cnic(raw_cnic)
        self.cnic_encrypted = encrypt_sensitive(formatted)

    def get_decrypted_cnic(self) -> str:
        """Admin-only helper to inspect full CNIC."""
        return decrypt_sensitive(self.cnic_encrypted)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def current_fee_summary(self) -> dict:
        """Aggregate this student's own fee records safely."""
        from decimal import Decimal

        total = sum((Decimal(str(f.total_fee)) for f in self.fee_records), Decimal("0.00"))
        paid = sum((Decimal(str(f.paid_amount)) for f in self.fee_records), Decimal("0.00"))
        remaining = max(Decimal("0.00"), total - paid)
        latest = self.fee_records[0] if self.fee_records else None
        if not self.fee_records:
            status = "Not Assigned"
        elif any(f.status == "Overdue" for f in self.fee_records):
            status = "Overdue"
        elif remaining == Decimal("0.00") and total > Decimal("0.00"):
            status = "Paid"
        elif paid > Decimal("0.00"):
            status = "Partially Paid"
        else:
            status = "Unpaid"
        return {
            "total": total,
            "paid": paid,
            "remaining": remaining,
            "status": status,
            "latest_due_date": latest.due_date if latest else None,
        }

    def __repr__(self) -> str:
        return f"<Student {self.registration_id} - {self.full_name}>"


class StudentApplication(db.Model):
    """Formal registration application awaiting admin approval."""

    __tablename__ = "student_applications"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), unique=True, nullable=False)
    application_number = db.Column(db.String(32), unique=True, nullable=False, index=True)
    status = db.Column(db.String(30), nullable=False, default="Pending", index=True)
    preferred_plan = db.Column(db.String(30), nullable=False)
    pickup_location = db.Column(db.String(180), nullable=False)
    destination = db.Column(db.String(180), nullable=False)
    reviewed_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    admin_notes = db.Column(db.Text, nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    student = db.relationship("Student", back_populates="application")
    reviewed_by = db.relationship("Admin", foreign_keys=[reviewed_by_admin_id])

    def __repr__(self) -> str:
        return f"<StudentApplication {self.application_number} ({self.status})>"
