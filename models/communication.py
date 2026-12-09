from datetime import datetime, timezone
from database import db


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Notification(db.Model):
    """Student-specific notifications (approvals, fees, routes, announcements)."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40), nullable=False, default="General")
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    student = db.relationship("Student", back_populates="notifications")

    def __repr__(self) -> str:
        return f"<Notification id={self.id} student={self.student_id}>"


class Announcement(db.Model):
    """Broadcast or targeted announcements sent by Admin."""

    __tablename__ = "announcements"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40), nullable=False, default="General")
    target_audience = db.Column(db.String(30), nullable=False, default="All")  # All, Selected
    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    created_by = db.relationship("Admin", foreign_keys=[created_by_admin_id])

    def __repr__(self) -> str:
        return f"<Announcement {self.title}>"


class Complaint(db.Model):
    """Student complaints and feedback with admin responses."""

    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    subject = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="Open", index=True)
    # Open, In Progress, Resolved
    admin_response = db.Column(db.Text, nullable=True)
    responded_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    responded_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    student = db.relationship("Student", back_populates="complaints")
    responded_by = db.relationship("Admin", foreign_keys=[responded_by_admin_id])

    def __repr__(self) -> str:
        return f"<Complaint id={self.id} status={self.status}>"


class ContactMessage(db.Model):
    """Public contact form inquiries persisted for admin review."""

    __tablename__ = "contact_messages"

    id = db.Column(db.Integer, primary_key=True)
    sender_name = db.Column(db.String(120), nullable=False)
    sender_phone = db.Column(db.String(30), nullable=False)
    sender_email = db.Column(db.String(160), nullable=True)
    subject = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    is_reviewed = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    def __repr__(self) -> str:
        return f"<ContactMessage id={self.id} from={self.sender_name}>"
