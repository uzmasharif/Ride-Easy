from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory, url_for
from flask_login import current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import DecimalField, PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, EqualTo, Length, NumberRange, Optional, ValidationError

from auth.decorators import student_required
from database import db
from models import Complaint, FeeRecord, Notification, Payment
from utilities.reports import make_payment_receipt_pdf
from utilities.security import is_valid_phone, validate_and_save_receipt

student_bp = Blueprint("student", __name__, url_prefix="/student")


class StudentProfileForm(FlaskForm):
    contact_number = StringField("Contact Number", validators=[DataRequired(), Length(min=10, max=20)])
    home_address = TextAreaField("Home Address", validators=[DataRequired(), Length(min=5, max=400)])
    pickup_location = StringField("Preferred Pickup Location", validators=[DataRequired(), Length(min=2, max=180)])
    new_password = PasswordField("New Password (Optional)", validators=[Optional(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[EqualTo("new_password", message="Passwords must match.")],
    )
    submit = SubmitField("Save Permitted Updates")

    def validate_contact_number(self, field):
        if not is_valid_phone(field.data):
            raise ValidationError("Enter a valid contact number.")


class BankTransferUploadForm(FlaskForm):
    fee_record_id = SelectField("Fee Record", coerce=int, validators=[DataRequired()])
    amount = DecimalField("Amount Transferred (PKR)", places=2, validators=[DataRequired(), NumberRange(min=1)])
    transaction_reference = StringField("Bank Transaction / IBFT Reference", validators=[DataRequired(), Length(min=3, max=100)])
    receipt_file = FileField(
        "Upload Bank Transfer Receipt (PNG/JPG/WEBP/PDF)",
        validators=[
            FileRequired(),
            FileAllowed(["png", "jpg", "jpeg", "webp", "pdf"], "Allowed formats: PNG, JPG, JPEG, WEBP, PDF."),
        ],
    )
    remarks = StringField("Remarks (Optional)", validators=[Optional(), Length(max=250)])
    submit = SubmitField("Submit Receipt for Admin Verification")


class ComplaintForm(FlaskForm):
    subject = StringField("Complaint Subject", validators=[DataRequired(), Length(min=3, max=180)])
    description = TextAreaField("Complaint Description", validators=[DataRequired(), Length(min=10, max=2000)])
    submit = SubmitField("Submit Complaint")


@student_bp.route("/dashboard")
@student_required
def dashboard():
    for fee in current_user.fee_records:
        fee.recalculate()
    db.session.commit()

    fee_summary = current_user.current_fee_summary
    assignment = current_user.transport_assignment
    unread_notifications = Notification.query.filter_by(student_id=current_user.id, is_read=False).count()
    recent_notifications = (
        Notification.query.filter_by(student_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "student/dashboard.html",
        student=current_user,
        assignment=assignment,
        fee_summary=fee_summary,
        unread_notifications=unread_notifications,
        recent_notifications=recent_notifications,
    )


@student_bp.route("/profile", methods=["GET", "POST"])
@student_required
def profile():
    form = StudentProfileForm(obj=current_user)
    if form.validate_on_submit():
        current_user.contact_number = form.contact_number.data.strip()
        current_user.home_address = form.home_address.data.strip()
        current_user.pickup_location = form.pickup_location.data.strip()
        if form.new_password.data:
            current_user.set_password(form.new_password.data)
        db.session.commit()
        flash("Your permitted profile information has been updated.", "success")
        return redirect(url_for("student.profile"))
    return render_template("student/profile.html", student=current_user, form=form)


@student_bp.route("/transport")
@student_required
def transport():
    assignment = current_user.transport_assignment
    return render_template("student/transport.html", student=current_user, assignment=assignment)


@student_bp.route("/fees", methods=["GET", "POST"])
@student_required
def fees():
    for fee in current_user.fee_records:
        fee.recalculate()
    db.session.commit()

    payable_records = [f for f in current_user.fee_records if Decimal(str(f.remaining_amount)) > Decimal("0.00")]
    form = BankTransferUploadForm()
    form.fee_record_id.choices = [
        (f.id, f"{f.billing_period} ({f.plan_type}) — Remaining PKR {f.remaining_amount:,.2f}")
        for f in payable_records
    ]

    if request.method == "POST":
        if not payable_records:
            flash("You have no outstanding fee record available for payment submission.", "info")
            return redirect(url_for("student.fees"))

        if form.validate_on_submit():
            fee_rec = FeeRecord.query.filter_by(id=form.fee_record_id.data, student_id=current_user.id).first()
            if not fee_rec:
                abort(403)
            try:
                amount_val = Decimal(str(form.amount.data))
            except (InvalidOperation, TypeError):
                flash("Invalid payment amount.", "danger")
                return redirect(url_for("student.fees"))

            if amount_val <= Decimal("0.00"):
                flash("Payment amount must be greater than zero.", "danger")
                return redirect(url_for("student.fees"))

            ok, result = validate_and_save_receipt(form.receipt_file.data, prefix=f"stu{current_user.id}")
            if not ok:
                flash(result, "danger")
                return redirect(url_for("student.fees"))

            payment = Payment(
                fee_record_id=fee_rec.id,
                student_id=current_user.id,
                amount=amount_val,
                payment_method="Bank Transfer",
                transaction_reference=form.transaction_reference.data.strip(),
                receipt_file=result,
                verification_status="Pending",
                remarks=(form.remarks.data or "").strip() or None,
            )
            db.session.add(payment)
            db.session.commit()
            flash(
                "Your bank transfer receipt has been uploaded and is pending admin verification. "
                "Your balance will update once verified.",
                "success",
            )
            return redirect(url_for("student.fees"))

    fee_summary = current_user.current_fee_summary
    payments = (
        Payment.query.filter_by(student_id=current_user.id)
        .order_by(Payment.payment_date.desc())
        .all()
    )
    return render_template(
        "student/fees.html",
        student=current_user,
        fee_records=current_user.fee_records,
        fee_summary=fee_summary,
        payments=payments,
        form=form,
        has_payable=bool(payable_records),
    )


@student_bp.route("/receipt/<int:payment_id>")
@student_required
def download_receipt(payment_id: int):
    payment = Payment.query.get_or_404(payment_id)
    if payment.student_id != current_user.id:
        abort(403)
    if payment.verification_status != "Verified":
        flash("Receipts are only downloadable for admin-verified payments.", "warning")
        return redirect(url_for("student.fees"))
    return make_payment_receipt_pdf(payment)


@student_bp.route("/receipt-file/<int:payment_id>")
@student_required
def view_uploaded_receipt(payment_id: int):
    payment = Payment.query.get_or_404(payment_id)
    if payment.student_id != current_user.id or not payment.receipt_file:
        abort(403)
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    return send_from_directory(upload_dir, payment.receipt_file)


@student_bp.route("/notifications", methods=["GET", "POST"])
@student_required
def notifications():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "mark_all":
            Notification.query.filter_by(student_id=current_user.id, is_read=False).update({"is_read": True})
            db.session.commit()
            flash("All notifications marked as read.", "success")
        elif action == "mark_one":
            nid = request.form.get("notification_id", type=int)
            notif = Notification.query.filter_by(id=nid, student_id=current_user.id).first()
            if notif:
                notif.is_read = True
                db.session.commit()
        return redirect(url_for("student.notifications"))

    items = (
        Notification.query.filter_by(student_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return render_template("student/notifications.html", student=current_user, notifications=items)


@student_bp.route("/complaints", methods=["GET", "POST"])
@student_required
def complaints():
    form = ComplaintForm()
    if form.validate_on_submit():
        comp = Complaint(
            student_id=current_user.id,
            subject=form.subject.data.strip(),
            description=form.description.data.strip(),
            status="Open",
        )
        db.session.add(comp)
        db.session.commit()
        flash("Your complaint/feedback has been submitted to administration.", "success")
        return redirect(url_for("student.complaints"))

    items = (
        Complaint.query.filter_by(student_id=current_user.id)
        .order_by(Complaint.created_at.desc())
        .all()
    )
    return render_template("student/complaints.html", student=current_user, complaints=items, form=form)
