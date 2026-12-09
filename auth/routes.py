from datetime import datetime, timezone
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user
from sqlalchemy import func

from auth.forms import AdminLoginForm, StudentLoginForm, StudentRegistrationForm
from database import db
from models import Admin, Route, Student, StudentApplication
from utilities.security import hash_cnic

auth_bp = Blueprint("auth", __name__)


def _generate_unique_ids() -> tuple[str, str]:
    """Generate sequential, collision-safe Registration ID and Application Number."""
    year = datetime.now(timezone.utc).year
    count = Student.query.count() + 1
    while True:
        reg_id = f"RE-{year}-{count:04d}"
        app_no = f"APP-{year}-{count:04d}"
        if (
            not Student.query.filter_by(registration_id=reg_id).first()
            and not StudentApplication.query.filter_by(application_number=app_no).first()
        ):
            return reg_id, app_no
        count += 1


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Public student registration portal."""
    if current_user.is_authenticated:
        if getattr(current_user, "is_admin", False):
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("student.dashboard"))

    form = StudentRegistrationForm()
    available_routes = Route.query.filter_by(is_active=True).order_by(Route.route_name.asc()).all()
    pickup_suggestions = sorted(
        {stop.stop_name for r in available_routes for stop in r.stops}
    )

    if form.validate_on_submit():
        normalized_email = form.email.data.strip().lower()
        cnic_digest = hash_cnic(form.cnic.data)

        existing_email = Student.query.filter(func.lower(Student.email) == normalized_email).first()
        if existing_email:
            flash("An account with this email address is already registered.", "danger")
            return render_template(
                "public/register.html",
                form=form,
                pickup_suggestions=pickup_suggestions,
            )

        existing_cnic = Student.query.filter_by(cnic_hash=cnic_digest).first()
        if existing_cnic:
            flash("A registration with this CNIC / B-Form number already exists.", "danger")
            return render_template(
                "public/register.html",
                form=form,
                pickup_suggestions=pickup_suggestions,
            )

        reg_id, app_no = _generate_unique_ids()
        student = Student(
            registration_id=reg_id,
            full_name=form.full_name.data.strip(),
            father_name=form.father_name.data.strip(),
            institution_name=form.institution_name.data.strip(),
            institution_type=form.institution_type.data,
            department=form.department.data.strip(),
            semester_class=form.semester_class.data.strip(),
            contact_number=form.contact_number.data.strip(),
            email=normalized_email,
            home_address=form.home_address.data.strip(),
            pickup_location=form.pickup_location.data.strip(),
            destination=form.destination.data.strip(),
            preferred_plan=form.preferred_plan.data,
            status="Pending",
            account_active=False,
        )
        student.set_cnic(form.cnic.data)
        student.set_password(form.password.data)

        db.session.add(student)
        db.session.flush()

        application = StudentApplication(
            student_id=student.id,
            application_number=app_no,
            status="Pending",
            preferred_plan=student.preferred_plan,
            pickup_location=student.pickup_location,
            destination=student.destination,
        )
        db.session.add(application)
        db.session.commit()

        return render_template(
            "public/register_success.html",
            registration_id=student.registration_id,
            application_number=application.application_number,
            student_name=student.full_name,
        )

    return render_template(
        "public/register.html",
        form=form,
        pickup_suggestions=pickup_suggestions,
    )


@auth_bp.route("/student/login", methods=["GET", "POST"])
def student_login():
    """Separate Student Login page."""
    if current_user.is_authenticated:
        if getattr(current_user, "is_admin", False):
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("student.dashboard"))

    form = StudentLoginForm()
    status_notice = None

    if form.validate_on_submit():
        ident = form.identifier.data.strip()
        student = Student.query.filter(
            (func.lower(Student.email) == ident.lower())
            | (func.upper(Student.registration_id) == ident.upper())
        ).first()

        if not student or not student.check_password(form.password.data):
            flash("Invalid Email / Registration ID or Password.", "danger")
            return render_template("student/login.html", form=form, status_notice=None)

        if student.status == "Pending":
            status_notice = {
                "type": "warning",
                "title": "Application Pending Approval",
                "message": (
                    f"Registration ID {student.registration_id}: Your registration request is currently "
                    "awaiting admin approval. Full portal access will be unlocked once approved."
                ),
            }
            return render_template("student/login.html", form=form, status_notice=status_notice)

        if student.status == "Rejected":
            reason = student.rejection_reason or "No reason specified by administration."
            status_notice = {
                "type": "danger",
                "title": "Application Rejected",
                "message": f"Registration ID {student.registration_id}: Your application was rejected. Reason: {reason}",
            }
            return render_template("student/login.html", form=form, status_notice=status_notice)

        if student.status == "Suspended" or not student.account_active:
            status_notice = {
                "type": "danger",
                "title": "Account Suspended",
                "message": (
                    f"Registration ID {student.registration_id}: Your transport access has been temporarily "
                    "suspended. Please contact Ride Easy administration at 03554241097."
                ),
            }
            return render_template("student/login.html", form=form, status_notice=status_notice)

        login_user(student)
        next_page = request.args.get("next")
        if next_page and next_page.startswith("/student"):
            return redirect(next_page)
        flash(f"Welcome back, {student.full_name}!", "success")
        return redirect(url_for("student.dashboard"))

    return render_template("student/login.html", form=form, status_notice=status_notice)


@auth_bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    """Separate Admin Login page requiring Admin Name, CNIC, and Password."""
    if current_user.is_authenticated:
        if getattr(current_user, "is_admin", False):
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("student.dashboard"))

    form = AdminLoginForm()
    if form.validate_on_submit():
        name_input = form.admin_name.data.strip()
        admin = Admin.query.filter(func.lower(Admin.name) == name_input.lower()).first()

        # All three factors (Admin Name, CNIC, and Password) are mandatory and verified together.
        if (
            not admin
            or not admin.is_active
            or not admin.check_cnic(form.cnic.data)
            or not admin.check_password(form.password.data)
        ):
            flash("Invalid administrator credentials. Admin Name, CNIC, and Password must all match.", "danger")
            return render_template("admin/login.html", form=form)

        login_user(admin)
        next_page = request.args.get("next")
        if next_page and next_page.startswith("/admin"):
            return redirect(next_page)
        flash(f"Signed in as Administrator ({admin.name}).", "success")
        return redirect(url_for("admin.dashboard"))

    return render_template("admin/login.html", form=form)


@auth_bp.route("/student/logout", methods=["POST"])
def student_logout():
    logout_user()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("auth.student_login"))


@auth_bp.route("/admin/logout", methods=["POST"])
def admin_logout():
    logout_user()
    flash("Administrator session closed securely.", "info")
    return redirect(url_for("auth.admin_login"))
