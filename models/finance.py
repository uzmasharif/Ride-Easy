from datetime import date, datetime, timezone
from decimal import Decimal

from database import db


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class FeeRecord(db.Model):
    """Assigned transport fee record for an individual student."""

    __tablename__ = "fee_records"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    route_id = db.Column(db.Integer, db.ForeignKey("routes.id", ondelete="SET NULL"), nullable=True, index=True)
    billing_period = db.Column(db.String(80), nullable=False)
    plan_type = db.Column(db.String(30), nullable=False, default="Monthly")  # Monthly, Semester
    base_fee = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    discount_amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    additional_charges = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    total_fee = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    paid_amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    remaining_amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    due_date = db.Column(db.Date, nullable=False, index=True)
    status = db.Column(db.String(30), nullable=False, default="Unpaid", index=True)
    # Paid, Partially Paid, Unpaid, Overdue
    notes = db.Column(db.Text, nullable=True)
    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    student = db.relationship("Student", back_populates="fee_records")
    route = db.relationship("Route", back_populates="fee_records")
    payments = db.relationship(
        "Payment",
        back_populates="fee_record",
        order_by="Payment.payment_date.desc()",
        cascade="all, delete-orphan",
    )

    def recalculate(self, reference_date: date | None = None) -> None:
        """Recompute total_fee, verified paid_amount, remaining_amount, and status."""
        today = reference_date or date.today()
        base = Decimal(str(self.base_fee or 0))
        discount = Decimal(str(self.discount_amount or 0))
        extra = Decimal(str(self.additional_charges or 0))
        total = max(Decimal("0.00"), base - discount + extra)

        verified_paid = sum(
            (Decimal(str(p.amount)) for p in self.payments if p.verification_status == "Verified"),
            Decimal("0.00"),
        )
        remaining = max(Decimal("0.00"), total - verified_paid)

        self.total_fee = total
        self.paid_amount = verified_paid
        self.remaining_amount = remaining

        if remaining == Decimal("0.00"):
            self.status = "Paid"
        elif self.due_date and today > self.due_date:
            self.status = "Overdue"
        elif verified_paid > Decimal("0.00"):
            self.status = "Partially Paid"
        else:
            self.status = "Unpaid"

    @property
    def is_overdue(self) -> bool:
        return Decimal(str(self.remaining_amount)) > Decimal("0.00") and bool(
            self.due_date and date.today() > self.due_date
        )

    def __repr__(self) -> str:
        return f"<FeeRecord id={self.id} student={self.student_id} status={self.status}>"


class Payment(db.Model):
    """Individual payment transaction; multiple payments accumulate without overwriting."""

    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)
    fee_record_id = db.Column(db.Integer, db.ForeignKey("fee_records.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    payment_method = db.Column(db.String(30), nullable=False)  # Cash, Bank Transfer
    transaction_reference = db.Column(db.String(100), nullable=True)
    receipt_number = db.Column(db.String(40), unique=True, nullable=True, index=True)
    receipt_file = db.Column(db.String(255), nullable=True)
    payment_date = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)
    verification_status = db.Column(db.String(30), nullable=False, default="Pending", index=True)
    # Pending, Verified, Rejected
    verified_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    verified_at = db.Column(db.DateTime, nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    fee_record = db.relationship("FeeRecord", back_populates="payments")
    student = db.relationship("Student", back_populates="payments")
    verified_by = db.relationship("Admin", foreign_keys=[verified_by_admin_id])

    def __repr__(self) -> str:
        return f"<Payment id={self.id} amount={self.amount} status={self.verification_status}>"
