from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user
from sqlalchemy import func

from auth.decorators import admin_required
from database import db
from models import (
    Announcement,
    Complaint,
    ContactMessage,
    Driver,
    FeeRecord,
    Notification,
    Payment,
    Route,
    RouteStop,
    Student,
    StudentApplication,
    TransportAssignment,
    Vehicle,
)
from utilities.finance_helpers import (
    compute_chart_series,
    compute_financial_overview,
    generate_receipt_number,
    parse_date_filter,
)
from utilities.reports import make_csv_response, make_payment_receipt_pdf, make_pdf_table_response
from utilities.security import hash_cnic, is_valid_cnic, is_valid_phone

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _create_student_notification(student_id: int, title: str, message: str, category: str = "General") -> None:
    db.session.add(
        Notification(
            student_id=student_id,
            title=title,
            message=message,
            category=category,
        )
    )


def _refresh_all_fees() -> None:
    today = date.today()
    for fr in FeeRecord.query.all():
        fr.recalculate(reference_date=today)
    db.session.commit()


@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    _refresh_all_fees()
    overview = compute_financial_overview()
    charts = compute_chart_series()

    stats = {
        "total_students": Student.query.count(),
        "approved_students": Student.query.filter_by(status="Approved").count(),
        "pending_applications": Student.query.filter_by(status="Pending").count(),
        "rejected_applications": Student.query.filter_by(status="Rejected").count(),
        "active_students": Student.query.filter_by(status="Approved", account_active=True).count(),
        "total_vehicles": Vehicle.query.count(),
        "available_routes": Route.query.filter_by(is_active=True).count(),
        "total_fee_collected": overview["total_money_collected"],
        "total_pending_fees": overview["total_outstanding_fees"],
        "total_overdue_fees": overview["total_overdue_fees"],
        "pending_verifications": Payment.query.filter_by(verification_status="Pending").count(),
        "open_complaints": Complaint.query.filter(Complaint.status != "Resolved").count(),
    }

    pending_students = (
        Student.query.filter_by(status="Pending")
        .order_by(Student.created_at.desc())
        .limit(6)
        .all()
    )
    pending_payments = (
        Payment.query.filter_by(verification_status="Pending")
        .order_by(Payment.created_at.desc())
        .limit(6)
        .all()
    )
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        overview=overview,
        charts=charts,
        pending_students=pending_students,
        pending_payments=pending_payments,
    )


# ---------------------------------------------------------------------------
# Student & Application Management
# ---------------------------------------------------------------------------
@admin_bp.route("/students")
@admin_required
def students():
    q = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip()
    inst_type = (request.args.get("institution_type") or "").strip()
    route_id = request.args.get("route_id", type=int)

    query = Student.query
    if status_filter:
        query = query.filter(Student.status == status_filter)
    if inst_type:
        query = query.filter(Student.institution_type == inst_type)
    if route_id:
        query = query.join(TransportAssignment, TransportAssignment.student_id == Student.id).filter(
            TransportAssignment.route_id == route_id
        )
    if q:
        like_q = f"%{q}%"
        query = query.filter(
            Student.full_name.ilike(like_q)
            | Student.registration_id.ilike(like_q)
            | Student.email.ilike(like_q)
            | Student.institution_name.ilike(like_q)
        )

    student_list = query.order_by(Student.created_at.desc()).all()
    routes = Route.query.order_by(Route.route_name.asc()).all()
    return render_template(
        "admin/students.html",
        students=student_list,
        routes=routes,
        filters={"q": q, "status": status_filter, "institution_type": inst_type, "route_id": route_id},
    )


@admin_bp.route("/students/<int:student_id>")
@admin_required
def student_detail(student_id: int):
    student = Student.query.get_or_404(student_id)
    for fr in student.fee_records:
        fr.recalculate()
    db.session.commit()

    routes = Route.query.filter_by(is_active=True).order_by(Route.route_name.asc()).all()
    vehicles = Vehicle.query.filter_by(vehicle_status="Active").order_by(Vehicle.registration_number.asc()).all()
    return render_template(
        "admin/student_detail.html",
        student=student,
        decrypted_cnic=student.get_decrypted_cnic(),
        fee_summary=student.current_fee_summary,
        routes=routes,
        vehicles=vehicles,
    )


@admin_bp.route("/students/<int:student_id>/approve", methods=["POST"])
@admin_required
def approve_student(student_id: int):
    student = Student.query.get_or_404(student_id)
    student.status = "Approved"
    student.account_active = True
    student.rejection_reason = None

    if student.application:
        student.application.status = "Approved"
        student.application.reviewed_by_admin_id = current_user.id
        student.application.reviewed_at = _utc_now()
        student.application.rejection_reason = None

    _create_student_notification(
        student.id,
        "Registration Approved",
        (
            f"Congratulations {student.full_name}! Your Ride Easy registration ({student.registration_id}) "
            "has been approved. You now have full access to your Student Portal."
        ),
        category="Approval",
    )
    db.session.commit()
    flash(f"Student {student.full_name} ({student.registration_id}) approved and activated.", "success")
    return redirect(request.referrer or url_for("admin.student_detail", student_id=student.id))


@admin_bp.route("/students/<int:student_id>/reject", methods=["POST"])
@admin_required
def reject_student(student_id: int):
    student = Student.query.get_or_404(student_id)
    reason = (request.form.get("rejection_reason") or "").strip()
    if not reason:
        flash("Please provide a rejection reason before rejecting an application.", "danger")
        return redirect(request.referrer or url_for("admin.student_detail", student_id=student.id))

    student.status = "Rejected"
    student.account_active = False
    student.rejection_reason = reason

    if student.application:
        student.application.status = "Rejected"
        student.application.rejection_reason = reason
        student.application.reviewed_by_admin_id = current_user.id
        student.application.reviewed_at = _utc_now()

    _create_student_notification(
        student.id,
        "Registration Rejected",
        f"Your registration application ({student.registration_id}) was rejected. Reason: {reason}",
        category="Rejection",
    )
    db.session.commit()
    flash(f"Application for {student.full_name} has been rejected.", "warning")
    return redirect(request.referrer or url_for("admin.student_detail", student_id=student.id))


@admin_bp.route("/students/<int:student_id>/suspend", methods=["POST"])
@admin_required
def suspend_student(student_id: int):
    student = Student.query.get_or_404(student_id)
    reason = (request.form.get("reason") or "Temporarily suspended by administration.").strip()
    student.status = "Suspended"
    student.account_active = False
    if student.transport_assignment:
        student.transport_assignment.status = "Suspended"

    _create_student_notification(
        student.id,
        "Account Suspended",
        f"Your transport account has been temporarily suspended. Note: {reason}",
        category="General",
    )
    db.session.commit()
    flash(f"Student {student.full_name} has been suspended.", "warning")
    return redirect(request.referrer or url_for("admin.student_detail", student_id=student.id))


@admin_bp.route("/students/<int:student_id>/reactivate", methods=["POST"])
@admin_required
def reactivate_student(student_id: int):
    student = Student.query.get_or_404(student_id)
    student.status = "Approved"
    student.account_active = True
    student.rejection_reason = None

    if student.transport_assignment:
        v = student.transport_assignment.vehicle
        if v and v.has_seat_available(excluding_student_id=student.id):
            student.transport_assignment.status = "Active"
        else:
            flash("Student reactivated, but assigned vehicle has no free seats to reactivate transport.", "warning")

    _create_student_notification(
        student.id,
        "Account Reactivated",
        "Your Ride Easy student account has been reactivated.",
        category="Approval",
    )
    db.session.commit()
    flash(f"Student {student.full_name} reactivated successfully.", "success")
    return redirect(request.referrer or url_for("admin.student_detail", student_id=student.id))


@admin_bp.route("/students/<int:student_id>/edit", methods=["POST"])
@admin_required
def edit_student(student_id: int):
    student = Student.query.get_or_404(student_id)
    full_name = (request.form.get("full_name") or "").strip()
    father_name = (request.form.get("father_name") or "").strip()
    institution_name = (request.form.get("institution_name") or "").strip()
    institution_type = (request.form.get("institution_type") or "").strip()
    department = (request.form.get("department") or "").strip()
    semester_class = (request.form.get("semester_class") or "").strip()
    contact_number = (request.form.get("contact_number") or "").strip()
    home_address = (request.form.get("home_address") or "").strip()
    pickup_location = (request.form.get("pickup_location") or "").strip()
    destination = (request.form.get("destination") or "").strip()
    preferred_plan = (request.form.get("preferred_plan") or "").strip()

    if not all([full_name, father_name, institution_name, institution_type, department, semester_class, contact_number, home_address, pickup_location, destination, preferred_plan]):
        flash("All student profile fields are required.", "danger")
        return redirect(url_for("admin.student_detail", student_id=student.id))
    if not is_valid_phone(contact_number):
        flash("Invalid contact number format.", "danger")
        return redirect(url_for("admin.student_detail", student_id=student.id))

    student.full_name = full_name
    student.father_name = father_name
    student.institution_name = institution_name
    student.institution_type = institution_type
    student.department = department
    student.semester_class = semester_class
    student.contact_number = contact_number
    student.home_address = home_address
    student.pickup_location = pickup_location
    student.destination = destination
    student.preferred_plan = preferred_plan
    db.session.commit()
    flash("Student information updated successfully.", "success")
    return redirect(url_for("admin.student_detail", student_id=student.id))


@admin_bp.route("/students/<int:student_id>/assign-transport", methods=["POST"])
@admin_required
def assign_transport(student_id: int):
    student = Student.query.get_or_404(student_id)
    if student.status != "Approved":
        flash("Only approved students can be assigned transport.", "danger")
        return redirect(url_for("admin.student_detail", student_id=student.id))

    route_id = request.form.get("route_id", type=int)
    vehicle_id = request.form.get("vehicle_id", type=int)
    pickup_location = (request.form.get("pickup_location") or student.pickup_location).strip()
    dropoff_location = (request.form.get("dropoff_location") or student.destination).strip()

    route = Route.query.get_or_404(route_id)
    vehicle = db.session.get(Vehicle, vehicle_id) if vehicle_id else route.vehicle
    if not vehicle:
        flash("Please select a valid vehicle for this assignment.", "danger")
        return redirect(url_for("admin.student_detail", student_id=student.id))

    if vehicle.vehicle_status != "Active":
        flash(f"Vehicle {vehicle.registration_number} is currently {vehicle.vehicle_status}.", "danger")
        return redirect(url_for("admin.student_detail", student_id=student.id))

    if not vehicle.has_seat_available(excluding_student_id=student.id):
        flash(
            f"Capacity reached! Vehicle {vehicle.registration_number} has {vehicle.capacity}/{vehicle.capacity} seats assigned.",
            "danger",
        )
        return redirect(url_for("admin.student_detail", student_id=student.id))

    assignment = student.transport_assignment
    is_update = assignment is not None
    if not assignment:
        assignment = TransportAssignment(student_id=student.id)
        db.session.add(assignment)

    assignment.route_id = route.id
    assignment.vehicle_id = vehicle.id
    assignment.pickup_location = pickup_location
    assignment.dropoff_location = dropoff_location
    assignment.status = "Active"
    assignment.assigned_by_admin_id = current_user.id
    assignment.assigned_at = _utc_now()

    _create_student_notification(
        student.id,
        "Transport Assignment Updated" if is_update else "Transport Assigned",
        (
            f"You have been assigned to Route '{route.route_name}' ({route.departure_time} - {route.arrival_time}) "
            f"on Vehicle {vehicle.registration_number} ({vehicle.vehicle_type}). Pickup: {pickup_location}."
        ),
        category="Route",
    )
    db.session.commit()
    flash(f"Transport assigned to {student.full_name} on {route.route_name} ({vehicle.registration_number}).", "success")
    return redirect(url_for("admin.student_detail", student_id=student.id))


# ---------------------------------------------------------------------------
# Complete Fee & Payment Management
# ---------------------------------------------------------------------------
def _parse_decimal(val: str | None, default: Decimal = Decimal("0.00")) -> Decimal:
    if val is None or str(val).strip() == "":
        return default
    return Decimal(str(val).strip())


@admin_bp.route("/fees", methods=["GET", "POST"])
@admin_required
def fees():
    if request.method == "POST":
        student_id = request.form.get("student_id", type=int)
        route_id = request.form.get("route_id", type=int)
        billing_period = (request.form.get("billing_period") or "").strip()
        plan_type = (request.form.get("plan_type") or "Monthly").strip()
        due_date_str = (request.form.get("due_date") or "").strip()
        notes = (request.form.get("notes") or "").strip() or None

        student = Student.query.get_or_404(student_id)
        route = db.session.get(Route, route_id) if route_id else None

        try:
            base_fee = _parse_decimal(request.form.get("base_fee"))
            discount = _parse_decimal(request.form.get("discount_amount"))
            additional = _parse_decimal(request.form.get("additional_charges"))
            due_dt = date.fromisoformat(due_date_str)
        except (InvalidOperation, ValueError):
            flash("Invalid fee amount or due date format.", "danger")
            return redirect(url_for("admin.fees"))

        if not billing_period or base_fee < Decimal("0") or discount < Decimal("0") or additional < Decimal("0"):
            flash("Please provide a valid billing period and non-negative amounts.", "danger")
            return redirect(url_for("admin.fees"))

        fr = FeeRecord(
            student_id=student.id,
            route_id=route.id if route else (student.transport_assignment.route_id if student.transport_assignment else None),
            billing_period=billing_period,
            plan_type=plan_type,
            base_fee=base_fee,
            discount_amount=discount,
            additional_charges=additional,
            due_date=due_dt,
            notes=notes,
            created_by_admin_id=current_user.id,
        )
        fr.recalculate()
        db.session.add(fr)
        _create_student_notification(
            student.id,
            "New Transport Fee Assigned",
            f"A fee of PKR {fr.total_fee:,.2f} for {billing_period} ({plan_type}) has been assigned. Due date: {due_dt.isoformat()}.",
            category="Fee",
        )
        db.session.commit()
        flash(f"Fee record created for {student.full_name} (PKR {fr.total_fee:,.2f}).", "success")
        return redirect(url_for("admin.fees"))

    _refresh_all_fees()
    preset = request.args.get("preset", "all")
    start_str = request.args.get("start_date")
    end_str = request.args.get("end_date")
    route_id = request.args.get("route_id", type=int)
    institution = (request.args.get("institution") or "").strip()
    status_filter = (request.args.get("status") or "").strip()
    q = (request.args.get("q") or "").strip()

    try:
        start_dt, end_dt = parse_date_filter(preset, start_str, end_str)
    except ValueError:
        start_dt, end_dt = None, None
        flash("Invalid custom date range.", "warning")

    overview = compute_financial_overview(
        start_date=start_dt,
        end_date=end_dt,
        route_id=route_id,
        institution=institution or None,
    )
    charts = compute_chart_series()

    fee_query = FeeRecord.query.join(Student, FeeRecord.student_id == Student.id)
    if route_id:
        fee_query = fee_query.filter(FeeRecord.route_id == route_id)
    if institution:
        fee_query = fee_query.filter(func.lower(Student.institution_name).contains(institution.lower()))
    if status_filter:
        fee_query = fee_query.filter(FeeRecord.status == status_filter)
    if start_dt:
        fee_query = fee_query.filter(FeeRecord.created_at >= datetime.combine(start_dt, datetime.min.time()))
    if end_dt:
        fee_query = fee_query.filter(FeeRecord.created_at <= datetime.combine(end_dt, datetime.max.time()))
    if q:
        like_q = f"%{q}%"
        fee_query = fee_query.filter(Student.full_name.ilike(like_q) | Student.registration_id.ilike(like_q))

    fee_records = fee_query.order_by(FeeRecord.created_at.desc()).all()
    students_list = Student.query.filter(Student.status.in_(["Approved", "Suspended"])).order_by(Student.full_name.asc()).all()
    routes_list = Route.query.order_by(Route.route_name.asc()).all()

    return render_template(
        "admin/fees.html",
        overview=overview,
        charts=charts,
        fee_records=fee_records,
        students=students_list,
        routes=routes_list,
        filters={
            "preset": preset,
            "start_date": start_str or "",
            "end_date": end_str or "",
            "route_id": route_id,
            "institution": institution,
            "status": status_filter,
            "q": q,
        },
    )


@admin_bp.route("/fees/<int:fee_id>/edit", methods=["POST"])
@admin_required
def edit_fee(fee_id: int):
    fr = FeeRecord.query.get_or_404(fee_id)
    try:
        fr.base_fee = _parse_decimal(request.form.get("base_fee"))
        fr.discount_amount = _parse_decimal(request.form.get("discount_amount"))
        fr.additional_charges = _parse_decimal(request.form.get("additional_charges"))
        fr.due_date = date.fromisoformat((request.form.get("due_date") or "").strip())
    except (InvalidOperation, ValueError):
        flash("Invalid fee numbers or due date.", "danger")
        return redirect(url_for("admin.fees"))

    fr.billing_period = (request.form.get("billing_period") or fr.billing_period).strip()
    fr.plan_type = (request.form.get("plan_type") or fr.plan_type).strip()
    fr.notes = (request.form.get("notes") or "").strip() or None
    fr.recalculate()
    db.session.commit()
    flash(f"Fee record #{fr.id} updated.", "success")
    return redirect(url_for("admin.fees"))


@admin_bp.route("/fees/<int:fee_id>/record-cash", methods=["POST"])
@admin_required
def record_cash_payment(fee_id: int):
    fr = FeeRecord.query.get_or_404(fee_id)
    try:
        amount = _parse_decimal(request.form.get("amount"))
    except InvalidOperation:
        flash("Invalid cash payment amount.", "danger")
        return redirect(url_for("admin.fees"))

    if amount <= Decimal("0.00"):
        flash("Payment amount must be greater than zero.", "danger")
        return redirect(url_for("admin.fees"))

    pay_date_str = (request.form.get("payment_date") or "").strip()
    pay_dt = datetime.combine(date.fromisoformat(pay_date_str), datetime.min.time()) if pay_date_str else _utc_now()
    remarks = (request.form.get("remarks") or "Cash payment recorded by Admin").strip()

    payment = Payment(
        fee_record_id=fr.id,
        student_id=fr.student_id,
        amount=amount,
        payment_method="Cash",
        transaction_reference="CASH-COUNTER",
        receipt_number=generate_receipt_number(),
        payment_date=pay_dt,
        verification_status="Verified",
        verified_by_admin_id=current_user.id,
        verified_at=_utc_now(),
        remarks=remarks,
    )
    db.session.add(payment)
    db.session.flush()
    fr.recalculate()
    _create_student_notification(
        fr.student_id,
        "Payment Confirmed",
        (
            f"Your cash payment of PKR {amount:,.2f} ({fr.billing_period}) has been recorded and verified. "
            f"Receipt: {payment.receipt_number}. Remaining balance: PKR {fr.remaining_amount:,.2f}."
        ),
        category="Payment",
    )
    db.session.commit()
    flash(f"Cash payment of PKR {amount:,.2f} recorded. Receipt: {payment.receipt_number}.", "success")
    return redirect(request.referrer or url_for("admin.fees"))


@admin_bp.route("/fees/paid")
@admin_required
def paid_students():
    _refresh_all_fees()
    q = (request.args.get("q") or "").strip()
    route_id = request.args.get("route_id", type=int)

    # Verified payments belonging to students whose fee record has been paid (or verified payments overview)
    query = (
        Payment.query.join(Student, Payment.student_id == Student.id)
        .join(FeeRecord, Payment.fee_record_id == FeeRecord.id)
        .filter(Payment.verification_status == "Verified")
    )
    if route_id:
        query = query.filter(FeeRecord.route_id == route_id)
    if q:
        like_q = f"%{q}%"
        query = query.filter(
            Student.full_name.ilike(like_q)
            | Student.registration_id.ilike(like_q)
            | Student.institution_name.ilike(like_q)
            | Payment.receipt_number.ilike(like_q)
        )

    paid_payments = query.order_by(Payment.payment_date.desc()).all()
    routes = Route.query.order_by(Route.route_name.asc()).all()
    return render_template(
        "admin/paid_students.html",
        paid_payments=paid_payments,
        routes=routes,
        filters={"q": q, "route_id": route_id},
    )


@admin_bp.route("/fees/unpaid")
@admin_required
def unpaid_students():
    _refresh_all_fees()
    q = (request.args.get("q") or "").strip()
    route_id = request.args.get("route_id", type=int)
    include_partial = request.args.get("include_partial", "1") == "1"

    statuses = ["Unpaid", "Overdue", "Partially Paid"] if include_partial else ["Unpaid", "Overdue"]
    query = (
        FeeRecord.query.join(Student, FeeRecord.student_id == Student.id)
        .filter(FeeRecord.remaining_amount > 0)
        .filter(FeeRecord.status.in_(statuses))
    )
    if not include_partial:
        query = query.filter(FeeRecord.paid_amount == 0)
    if route_id:
        query = query.filter(FeeRecord.route_id == route_id)
    if q:
        like_q = f"%{q}%"
        query = query.filter(
            Student.full_name.ilike(like_q)
            | Student.registration_id.ilike(like_q)
            | Student.institution_name.ilike(like_q)
        )

    records = query.order_by(FeeRecord.due_date.asc()).all()
    routes = Route.query.order_by(Route.route_name.asc()).all()
    return render_template(
        "admin/unpaid_students.html",
        records=records,
        routes=routes,
        filters={"q": q, "route_id": route_id, "include_partial": include_partial},
    )


@admin_bp.route("/payments")
@admin_required
def payments():
    status_filter = (request.args.get("status") or "").strip()
    query = Payment.query.join(Student, Payment.student_id == Student.id)
    if status_filter:
        query = query.filter(Payment.verification_status == status_filter)
    payment_list = query.order_by(Payment.created_at.desc()).all()
    return render_template("admin/payments.html", payments=payment_list, status_filter=status_filter)


@admin_bp.route("/payments/<int:payment_id>/verify", methods=["POST"])
@admin_required
def verify_payment(payment_id: int):
    payment = Payment.query.get_or_404(payment_id)
    action = request.form.get("action")
    fr = payment.fee_record

    if action == "approve":
        payment.verification_status = "Verified"
        payment.verified_by_admin_id = current_user.id
        payment.verified_at = _utc_now()
        payment.rejection_reason = None
        if not payment.receipt_number:
            payment.receipt_number = generate_receipt_number()
        db.session.flush()
        fr.recalculate()
        _create_student_notification(
            payment.student_id,
            "Payment Verified",
            (
                f"Your {payment.payment_method} payment of PKR {payment.amount:,.2f} has been verified. "
                f"Receipt Number: {payment.receipt_number}. Remaining Balance: PKR {fr.remaining_amount:,.2f}."
            ),
            category="Payment",
        )
        db.session.commit()
        flash(f"Payment #{payment.id} verified! Receipt: {payment.receipt_number}.", "success")
    elif action == "reject":
        reason = (request.form.get("rejection_reason") or "Receipt could not be verified.").strip()
        payment.verification_status = "Rejected"
        payment.verified_by_admin_id = current_user.id
        payment.verified_at = _utc_now()
        payment.rejection_reason = reason
        db.session.flush()
        fr.recalculate()
        _create_student_notification(
            payment.student_id,
            "Payment Submission Rejected",
            f"Your payment submission of PKR {payment.amount:,.2f} was rejected. Reason: {reason}",
            category="Payment",
        )
        db.session.commit()
        flash(f"Payment #{payment.id} marked as Rejected.", "warning")
    else:
        flash("Invalid verification action.", "danger")

    return redirect(request.referrer or url_for("admin.payments"))


@admin_bp.route("/payments/<int:payment_id>/receipt")
@admin_required
def download_payment_receipt(payment_id: int):
    payment = Payment.query.get_or_404(payment_id)
    if payment.verification_status != "Verified":
        flash("Official receipt PDF is generated only for verified payments.", "warning")
        return redirect(url_for("admin.payments"))
    return make_payment_receipt_pdf(payment)


@admin_bp.route("/payments/<int:payment_id>/receipt-file")
@admin_required
def view_payment_file(payment_id: int):
    payment = Payment.query.get_or_404(payment_id)
    if not payment.receipt_file:
        abort(404)
    return send_from_directory(Path(current_app.config["UPLOAD_FOLDER"]), payment.receipt_file)


# ---------------------------------------------------------------------------
# Vehicles, Routes, and Drivers
# ---------------------------------------------------------------------------
@admin_bp.route("/vehicles", methods=["GET", "POST"])
@admin_required
def vehicles():
    if request.method == "POST":
        reg_no = (request.form.get("registration_number") or "").strip().upper()
        v_type = (request.form.get("vehicle_type") or "").strip()
        capacity = request.form.get("capacity", type=int)
        driver_id = request.form.get("driver_id", type=int)
        driver_name = (request.form.get("driver_name") or "").strip() or None
        driver_contact = (request.form.get("driver_contact") or "").strip() or None
        v_status = (request.form.get("vehicle_status") or "Active").strip()
        m_status = (request.form.get("maintenance_status") or "Good").strip()

        if not reg_no or not v_type or not capacity or capacity < 1:
            flash("Vehicle registration number, type, and positive capacity are required.", "danger")
            return redirect(url_for("admin.vehicles"))
        if Vehicle.query.filter(func.upper(Vehicle.registration_number) == reg_no).first():
            flash("A vehicle with this registration number already exists.", "danger")
            return redirect(url_for("admin.vehicles"))

        driver = db.session.get(Driver, driver_id) if driver_id else None
        if driver:
            driver_name = driver.full_name
            driver_contact = driver.contact_number

        vehicle = Vehicle(
            registration_number=reg_no,
            vehicle_type=v_type,
            capacity=capacity,
            driver_id=driver.id if driver else None,
            driver_name=driver_name,
            driver_contact=driver_contact,
            vehicle_status=v_status,
            maintenance_status=m_status,
        )
        db.session.add(vehicle)
        db.session.commit()
        flash(f"Vehicle {reg_no} added to fleet.", "success")
        return redirect(url_for("admin.vehicles"))

    vehicle_list = Vehicle.query.order_by(Vehicle.registration_number.asc()).all()
    drivers_list = Driver.query.order_by(Driver.full_name.asc()).all()
    return render_template("admin/vehicles.html", vehicles=vehicle_list, drivers=drivers_list)


@admin_bp.route("/vehicles/<int:vehicle_id>/edit", methods=["POST"])
@admin_required
def edit_vehicle(vehicle_id: int):
    vehicle = Vehicle.query.get_or_404(vehicle_id)
    new_cap = request.form.get("capacity", type=int)
    if not new_cap or new_cap < vehicle.assigned_students_count:
        flash(
            f"Capacity cannot be less than currently assigned students ({vehicle.assigned_students_count}).",
            "danger",
        )
        return redirect(url_for("admin.vehicles"))

    vehicle.vehicle_type = (request.form.get("vehicle_type") or vehicle.vehicle_type).strip()
    vehicle.capacity = new_cap
    driver_id = request.form.get("driver_id", type=int)
    driver = db.session.get(Driver, driver_id) if driver_id else None
    vehicle.driver_id = driver.id if driver else None
    vehicle.driver_name = driver.full_name if driver else ((request.form.get("driver_name") or "").strip() or None)
    vehicle.driver_contact = driver.contact_number if driver else ((request.form.get("driver_contact") or "").strip() or None)
    vehicle.vehicle_status = (request.form.get("vehicle_status") or vehicle.vehicle_status).strip()
    vehicle.maintenance_status = (request.form.get("maintenance_status") or vehicle.maintenance_status).strip()
    db.session.commit()
    flash(f"Vehicle {vehicle.registration_number} updated.", "success")
    return redirect(url_for("admin.vehicles"))


@admin_bp.route("/vehicles/<int:vehicle_id>/delete", methods=["POST"])
@admin_required
def delete_vehicle(vehicle_id: int):
    vehicle = Vehicle.query.get_or_404(vehicle_id)
    if vehicle.assigned_students_count > 0 or vehicle.routes:
        flash("Cannot delete a vehicle assigned to active routes or students. Reassign first.", "danger")
        return redirect(url_for("admin.vehicles"))
    db.session.delete(vehicle)
    db.session.commit()
    flash(f"Vehicle {vehicle.registration_number} deleted.", "info")
    return redirect(url_for("admin.vehicles"))


@admin_bp.route("/routes", methods=["GET", "POST"])
@admin_required
def routes():
    if request.method == "POST":
        route_name = (request.form.get("route_name") or "").strip()
        route_code = (request.form.get("route_code") or "").strip().upper()
        origin = (request.form.get("origin") or "").strip()
        destination = (request.form.get("destination") or "").strip()
        departure_time = (request.form.get("departure_time") or "").strip()
        arrival_time = (request.form.get("arrival_time") or "").strip()
        vehicle_id = request.form.get("vehicle_id", type=int)
        description = (request.form.get("description") or "").strip() or None

        try:
            monthly_fee = _parse_decimal(request.form.get("monthly_fee"))
            semester_fee = _parse_decimal(request.form.get("semester_fee"))
        except InvalidOperation:
            flash("Invalid monthly or semester fee amount.", "danger")
            return redirect(url_for("admin.routes"))

        if not all([route_name, route_code, origin, destination, departure_time, arrival_time]):
            flash("All route fields are required.", "danger")
            return redirect(url_for("admin.routes"))
        if Route.query.filter((Route.route_name == route_name) | (Route.route_code == route_code)).first():
            flash("Route name or code already exists.", "danger")
            return redirect(url_for("admin.routes"))

        route = Route(
            route_name=route_name,
            route_code=route_code,
            origin=origin,
            destination=destination,
            departure_time=departure_time,
            arrival_time=arrival_time,
            monthly_fee=monthly_fee,
            semester_fee=semester_fee,
            vehicle_id=vehicle_id or None,
            is_active=True,
            description=description,
        )
        db.session.add(route)
        db.session.commit()
        flash(f"Route '{route_name}' created successfully.", "success")
        return redirect(url_for("admin.routes"))

    route_list = Route.query.order_by(Route.route_name.asc()).all()
    vehicles_list = Vehicle.query.order_by(Vehicle.registration_number.asc()).all()
    return render_template("admin/routes.html", routes=route_list, vehicles=vehicles_list)


@admin_bp.route("/routes/<int:route_id>/edit", methods=["POST"])
@admin_required
def edit_route(route_id: int):
    route = Route.query.get_or_404(route_id)
    try:
        route.monthly_fee = _parse_decimal(request.form.get("monthly_fee"), route.monthly_fee)
        route.semester_fee = _parse_decimal(request.form.get("semester_fee"), route.semester_fee)
    except InvalidOperation:
        flash("Invalid fee value.", "danger")
        return redirect(url_for("admin.routes"))

    route.route_name = (request.form.get("route_name") or route.route_name).strip()
    route.origin = (request.form.get("origin") or route.origin).strip()
    route.destination = (request.form.get("destination") or route.destination).strip()
    route.departure_time = (request.form.get("departure_time") or route.departure_time).strip()
    route.arrival_time = (request.form.get("arrival_time") or route.arrival_time).strip()
    route.vehicle_id = request.form.get("vehicle_id", type=int) or None
    route.is_active = request.form.get("is_active") == "1"
    route.description = (request.form.get("description") or "").strip() or None
    db.session.commit()
    flash(f"Route '{route.route_name}' updated.", "success")
    return redirect(url_for("admin.routes"))


@admin_bp.route("/routes/<int:route_id>/delete", methods=["POST"])
@admin_required
def delete_route(route_id: int):
    route = Route.query.get_or_404(route_id)
    if route.assignments:
        flash("Cannot delete a route with assigned students.", "danger")
        return redirect(url_for("admin.routes"))
    db.session.delete(route)
    db.session.commit()
    flash(f"Route '{route.route_name}' deleted.", "info")
    return redirect(url_for("admin.routes"))


@admin_bp.route("/routes/<int:route_id>/stops", methods=["POST"])
@admin_required
def add_route_stop(route_id: int):
    route = Route.query.get_or_404(route_id)
    stop_name = (request.form.get("stop_name") or "").strip()
    stop_type = (request.form.get("stop_type") or "Pickup").strip()
    pickup_time = (request.form.get("pickup_time") or "").strip() or None
    stop_order = request.form.get("stop_order", type=int) or (len(route.stops) + 1)

    if not stop_name:
        flash("Stop name is required.", "danger")
        return redirect(url_for("admin.routes"))

    db.session.add(
        RouteStop(
            route_id=route.id,
            stop_name=stop_name,
            stop_type=stop_type,
            pickup_time=pickup_time,
            stop_order=stop_order,
        )
    )
    db.session.commit()
    flash(f"Stop '{stop_name}' added to {route.route_name}.", "success")
    return redirect(url_for("admin.routes"))


@admin_bp.route("/routes/stops/<int:stop_id>/delete", methods=["POST"])
@admin_required
def delete_route_stop(stop_id: int):
    stop = RouteStop.query.get_or_404(stop_id)
    db.session.delete(stop)
    db.session.commit()
    flash("Route stop removed.", "info")
    return redirect(url_for("admin.routes"))


@admin_bp.route("/drivers", methods=["GET", "POST"])
@admin_required
def drivers():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        cnic = (request.form.get("cnic") or "").strip()
        contact = (request.form.get("contact_number") or "").strip()
        licence = (request.form.get("licence_number") or "").strip().upper()
        emp_status = (request.form.get("employment_status") or "Active").strip()

        if not all([full_name, cnic, contact, licence]):
            flash("All driver fields are required.", "danger")
            return redirect(url_for("admin.drivers"))
        if not is_valid_cnic(cnic):
            flash("Please enter a valid 13-digit driver CNIC.", "danger")
            return redirect(url_for("admin.drivers"))
        if not is_valid_phone(contact):
            flash("Please enter a valid driver contact number.", "danger")
            return redirect(url_for("admin.drivers"))
        if Driver.query.filter_by(cnic_hash=hash_cnic(cnic)).first():
            flash("A driver with this CNIC already exists.", "danger")
            return redirect(url_for("admin.drivers"))
        if Driver.query.filter(func.upper(Driver.licence_number) == licence).first():
            flash("A driver with this driving licence number already exists.", "danger")
            return redirect(url_for("admin.drivers"))

        driver = Driver(
            full_name=full_name,
            contact_number=contact,
            licence_number=licence,
            employment_status=emp_status,
        )
        driver.set_cnic(cnic)
        db.session.add(driver)
        db.session.commit()
        flash(f"Driver {full_name} added successfully.", "success")
        return redirect(url_for("admin.drivers"))

    driver_list = Driver.query.order_by(Driver.full_name.asc()).all()
    return render_template("admin/drivers.html", drivers=driver_list)


@admin_bp.route("/drivers/<int:driver_id>/edit", methods=["POST"])
@admin_required
def edit_driver(driver_id: int):
    driver = Driver.query.get_or_404(driver_id)
    contact = (request.form.get("contact_number") or driver.contact_number).strip()
    if not is_valid_phone(contact):
        flash("Invalid phone number.", "danger")
        return redirect(url_for("admin.drivers"))
    driver.full_name = (request.form.get("full_name") or driver.full_name).strip()
    driver.contact_number = contact
    driver.employment_status = (request.form.get("employment_status") or driver.employment_status).strip()
    for v in driver.vehicles:
        v.driver_name = driver.full_name
        v.driver_contact = driver.contact_number
    db.session.commit()
    flash(f"Driver {driver.full_name} updated.", "success")
    return redirect(url_for("admin.drivers"))


# ---------------------------------------------------------------------------
# Notifications, Announcements, and Complaints
# ---------------------------------------------------------------------------
@admin_bp.route("/notifications", methods=["GET", "POST"])
@admin_required
def notifications():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        message = (request.form.get("message") or "").strip()
        category = (request.form.get("category") or "Announcement").strip()
        audience = (request.form.get("target_audience") or "All").strip()
        selected_ids = request.form.getlist("student_ids", type=int)

        if not title or not message:
            flash("Notification title and message are required.", "danger")
            return redirect(url_for("admin.notifications"))

        if audience == "Selected":
            targets = Student.query.filter(Student.id.in_(selected_ids)).all()
            if not targets:
                flash("Please select at least one student for targeted announcements.", "danger")
                return redirect(url_for("admin.notifications"))
        else:
            targets = Student.query.filter_by(status="Approved").all()

        ann = Announcement(
            title=title,
            message=message,
            category=category,
            target_audience=audience,
            created_by_admin_id=current_user.id,
        )
        db.session.add(ann)
        for stu in targets:
            _create_student_notification(stu.id, title, message, category=category)
        db.session.commit()
        flash(f"Announcement sent to {len(targets)} student(s).", "success")
        return redirect(url_for("admin.notifications"))

    announcements_list = Announcement.query.order_by(Announcement.created_at.desc()).limit(20).all()
    students_list = Student.query.filter_by(status="Approved").order_by(Student.full_name.asc()).all()
    return render_template(
        "admin/notifications.html",
        announcements=announcements_list,
        students=students_list,
    )


@admin_bp.route("/complaints", methods=["GET", "POST"])
@admin_required
def complaints():
    if request.method == "POST":
        comp_id = request.form.get("complaint_id", type=int)
        comp = Complaint.query.get_or_404(comp_id)
        status = (request.form.get("status") or comp.status).strip()
        response_text = (request.form.get("admin_response") or "").strip()

        comp.status = status
        if response_text:
            comp.admin_response = response_text
            comp.responded_by_admin_id = current_user.id
            comp.responded_at = _utc_now()
            _create_student_notification(
                comp.student_id,
                f"Complaint Update ({status})",
                f"Response to '{comp.subject}': {response_text}",
                category="Complaint",
            )
        db.session.commit()
        flash(f"Complaint #{comp.id} updated ({status}).", "success")
        return redirect(url_for("admin.complaints"))

    complaints_list = Complaint.query.order_by(Complaint.created_at.desc()).all()
    inquiries = ContactMessage.query.order_by(ContactMessage.created_at.desc()).all()
    return render_template("admin/complaints.html", complaints=complaints_list, inquiries=inquiries)


@admin_bp.route("/inquiries/<int:msg_id>/mark-reviewed", methods=["POST"])
@admin_required
def mark_inquiry_reviewed(msg_id: int):
    msg = ContactMessage.query.get_or_404(msg_id)
    msg.is_reviewed = True
    db.session.commit()
    flash("Contact inquiry marked as reviewed.", "success")
    return redirect(url_for("admin.complaints"))


# ---------------------------------------------------------------------------
# Reports & Exports (CSV + PDF)
# ---------------------------------------------------------------------------
@admin_bp.route("/reports")
@admin_required
def reports():
    _refresh_all_fees()
    overview = compute_financial_overview()
    routes_list = Route.query.order_by(Route.route_name.asc()).all()
    return render_template("admin/reports.html", overview=overview, routes=routes_list)


@admin_bp.route("/reports/export/<string:report_type>/<string:fmt>")
@admin_required
def export_report(report_type: str, fmt: str):
    if fmt not in {"csv", "pdf"}:
        abort(400)
    _refresh_all_fees()

    title = ""
    subtitle = "Official Administrative Report"
    headers: list[str] = []
    rows: list[list] = []
    summary_lines: list[str] | None = None

    if report_type == "student_registrations":
        title = "Student Registration Report"
        headers = ["Reg ID", "Full Name", "Father Name", "Institution", "Type", "Contact", "Pickup", "Plan", "Status", "Registered At"]
        for s in Student.query.order_by(Student.created_at.desc()).all():
            rows.append([
                s.registration_id, s.full_name, s.father_name, s.institution_name, s.institution_type,
                s.contact_number, s.pickup_location, s.preferred_plan, s.status, s.created_at.strftime("%Y-%m-%d"),
            ])

    elif report_type == "approved_students":
        title = "Approved Students Report"
        headers = ["Reg ID", "Full Name", "Institution", "Department", "Sem/Class", "Contact", "Route", "Vehicle"]
        for s in Student.query.filter_by(status="Approved").order_by(Student.full_name.asc()).all():
            r_name = s.transport_assignment.route.route_name if s.transport_assignment else "Unassigned"
            v_no = s.transport_assignment.vehicle.registration_number if s.transport_assignment else "Unassigned"
            rows.append([
                s.registration_id, s.full_name, s.institution_name, s.department, s.semester_class,
                s.contact_number, r_name, v_no,
            ])

    elif report_type == "route_students":
        title = "Route-wise Student Report"
        headers = ["Route Code", "Route Name", "Vehicle", "Reg ID", "Student Name", "Institution", "Pickup", "Drop-off"]
        for a in TransportAssignment.query.filter_by(status="Active").all():
            rows.append([
                a.route.route_code, a.route.route_name, a.vehicle.registration_number,
                a.student.registration_id, a.student.full_name, a.student.institution_name,
                a.pickup_location, a.dropoff_location,
            ])

    elif report_type == "vehicles":
        title = "Vehicle Fleet Report"
        headers = ["Vehicle No", "Type", "Capacity", "Assigned", "Available Seats", "Driver", "Driver Contact", "Status", "Maintenance"]
        for v in Vehicle.query.order_by(Vehicle.registration_number.asc()).all():
            rows.append([
                v.registration_number, v.vehicle_type, v.capacity, v.assigned_students_count,
                v.available_seats, v.effective_driver_name, v.effective_driver_contact,
                v.vehicle_status, v.maintenance_status,
            ])

    elif report_type == "paid_students":
        title = "Paid Students Report"
        headers = ["Receipt No", "Reg ID", "Student Name", "Institution", "Route", "Method", "Amount Paid (PKR)", "Payment Date"]
        for p in Payment.query.filter_by(verification_status="Verified").order_by(Payment.payment_date.desc()).all():
            r_name = p.fee_record.route.route_name if p.fee_record and p.fee_record.route else "N/A"
            rows.append([
                p.receipt_number, p.student.registration_id, p.student.full_name, p.student.institution_name,
                r_name, p.payment_method, f"{p.amount:,.2f}", p.payment_date.strftime("%Y-%m-%d"),
            ])

    elif report_type == "unpaid_students":
        title = "Unpaid & Pending Students Report"
        headers = ["Reg ID", "Student Name", "Institution", "Period", "Total Fee", "Paid", "Remaining", "Due Date", "Status"]
        recs = FeeRecord.query.filter(FeeRecord.remaining_amount > 0).order_by(FeeRecord.due_date.asc()).all()
        for f in recs:
            rows.append([
                f.student.registration_id, f.student.full_name, f.student.institution_name,
                f.billing_period, f"{f.total_fee:,.2f}", f"{f.paid_amount:,.2f}",
                f"{f.remaining_amount:,.2f}", f.due_date.isoformat(), f.status,
            ])

    elif report_type == "monthly_collection":
        title = "Monthly Fee Collection Report"
        headers = ["Month", "Verified Payments Count", "Total Collected (PKR)"]
        buckets: dict[str, list] = {}
        for p in Payment.query.filter_by(verification_status="Verified").order_by(Payment.payment_date.desc()).all():
            key = p.payment_date.strftime("%Y-%m (%B %Y)")
            entry = buckets.setdefault(key, [0, Decimal("0.00")])
            entry[0] += 1
            entry[1] += Decimal(str(p.amount))
        for k, (cnt, tot) in buckets.items():
            rows.append([k, cnt, f"{tot:,.2f}"])

    elif report_type == "outstanding_fees":
        title = "Outstanding Fees Report"
        ov = compute_financial_overview()
        summary_lines = [
            f"Total Assigned: PKR {ov['total_fees_assigned']:,.2f} | Collected: PKR {ov['total_money_collected']:,.2f} | Outstanding: PKR {ov['total_outstanding_fees']:,.2f}"
        ]
        headers = ["Reg ID", "Student Name", "Route", "Period", "Total Fee", "Paid Fee", "Remaining Balance", "Due Date", "Status"]
        for f in FeeRecord.query.filter(FeeRecord.remaining_amount > 0).order_by(FeeRecord.remaining_amount.desc()).all():
            rows.append([
                f.student.registration_id, f.student.full_name,
                f.route.route_name if f.route else "N/A", f.billing_period,
                f"{f.total_fee:,.2f}", f"{f.paid_amount:,.2f}", f"{f.remaining_amount:,.2f}",
                f.due_date.isoformat(), f.status,
            ])

    elif report_type == "overdue_fees":
        title = "Overdue Fees Report"
        today = date.today()
        headers = ["Reg ID", "Student Name", "Contact", "Period", "Total Fee", "Paid Fee", "Overdue Balance", "Due Date"]
        overdue = FeeRecord.query.filter(FeeRecord.remaining_amount > 0, FeeRecord.due_date < today).order_by(FeeRecord.due_date.asc()).all()
        for f in overdue:
            rows.append([
                f.student.registration_id, f.student.full_name, f.student.contact_number,
                f.billing_period, f"{f.total_fee:,.2f}", f"{f.paid_amount:,.2f}",
                f"{f.remaining_amount:,.2f}", f.due_date.isoformat(),
            ])
    else:
        abort(404)

    filename = f"ride_easy_{report_type}_{date.today().isoformat()}.{fmt}"
    if fmt == "csv":
        return make_csv_response(filename, headers, rows)
    return make_pdf_table_response(filename, title, subtitle, headers, rows, summary_lines=summary_lines)
