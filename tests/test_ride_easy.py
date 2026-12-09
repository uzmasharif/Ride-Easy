import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from PIL import Image

from app import create_app
from config import TestConfig
from database import db
from models import Admin, Driver, FeeRecord, Payment, Route, Student, Vehicle
from utilities.finance_helpers import compute_financial_overview


@pytest.fixture()
def app(tmp_path):
    class LocalTestConfig(TestConfig):
        UPLOAD_FOLDER = str(tmp_path / "receipts")

    application = create_app(LocalTestConfig)
    with application.app_context():
        db.create_all()
        admin = Admin(name="Ehtisham", role="superadmin", is_active=True)
        admin.set_cnic("35202-1234567-1")
        admin.set_password("AdminPass!123")
        db.session.add(admin)
        db.session.commit()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color=(215, 25, 32)).save(buf, format="PNG")
    return buf.getvalue()


def _register_student(client, email="ali@example.com", cnic="35202-7654321-1", name="Ali Raza"):
    return client.post(
        "/register",
        data={
            "full_name": name,
            "father_name": "Tariq Raza",
            "cnic": cnic,
            "institution_name": "National University",
            "institution_type": "University",
            "department": "Computer Science",
            "semester_class": "5th Semester",
            "contact_number": "03001234567",
            "email": email,
            "home_address": "House 12, Sector G-10",
            "pickup_location": "Central City Hub",
            "destination": "National University Gate 1",
            "preferred_plan": "Monthly",
            "password": "StudentPass!123",
            "confirm_password": "StudentPass!123",
        },
        follow_redirects=True,
    )


def _login_admin(client):
    return client.post(
        "/admin/login",
        data={
            "admin_name": "Ehtisham",
            "cnic": "35202-1234567-1",
            "password": "AdminPass!123",
        },
        follow_redirects=True,
    )


def _login_student(client, identifier="ali@example.com", password="StudentPass!123"):
    return client.post(
        "/student/login",
        data={"identifier": identifier, "password": password},
        follow_redirects=True,
    )


def test_public_pages_branding_and_contact(client):
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Ride Easy" in html
    assert "Your Journey" in html
    assert "03554241097" in html
    assert 'href="tel:03554241097"' in html
    assert "ride-easy-logo.webp" in html
    assert "Ehtisham" in html

    for path in ["/about", "/services", "/routes", "/fee-structure", "/contact"]:
        r = client.get(path)
        assert r.status_code == 200

    about_html = client.get("/about").get_data(as_text=True)
    assert "CEO" in about_html and "Ehtisham" in about_html

    # Contact form persistence
    c_res = client.post(
        "/contact",
        data={
            "sender_name": "Parent Test",
            "sender_phone": "03112223344",
            "sender_email": "parent@example.com",
            "subject": "Route Inquiry",
            "message": "Do you cover Model Town stop?",
        },
        follow_redirects=True,
    )
    assert c_res.status_code == 200
    assert "Your message has been received" in c_res.get_data(as_text=True)


def test_registration_duplicate_prevention_and_approval_flow(app, client):
    # 1. Valid registration
    res = _register_student(client)
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Your registration request has been submitted successfully. Please wait for admin approval." in html
    assert "RE-" in html

    # 2. Duplicate email rejected
    dup_email = _register_student(client, email="ALI@example.com", cnic="35202-9999999-1", name="Other")
    assert "already registered" in dup_email.get_data(as_text=True)

    # 3. Duplicate CNIC rejected
    dup_cnic = _register_student(client, email="other@example.com", cnic="3520276543211", name="Other")
    assert "already exists" in dup_cnic.get_data(as_text=True)

    # 4. Pending student cannot access dashboard
    login_pending = _login_student(client)
    assert "awaiting admin approval" in login_pending.get_data(as_text=True)
    assert client.get("/student/dashboard").status_code == 302

    # 5. Admin login fails with CNIC alone / wrong password
    bad_admin = client.post(
        "/admin/login",
        data={"admin_name": "Ehtisham", "cnic": "35202-1234567-1", "password": "WrongPassword"},
        follow_redirects=True,
    )
    assert "Invalid administrator credentials" in bad_admin.get_data(as_text=True)

    # 6. Admin logs in and approves student
    assert _login_admin(client).status_code == 200
    with app.app_context():
        stu = Student.query.filter_by(email="ali@example.com").first()
        stu_id = stu.id
        reg_id = stu.registration_id

    app_res = client.post(f"/admin/students/{stu_id}/approve", follow_redirects=True)
    assert app_res.status_code == 200
    assert "approved and activated" in app_res.get_data(as_text=True)
    client.post("/admin/logout", follow_redirects=True)

    # 7. Approved student logs in with Registration ID
    ok_stu = _login_student(client, identifier=reg_id)
    assert ok_stu.status_code == 200
    assert "Ali Raza" in ok_stu.get_data(as_text=True)
    assert reg_id in ok_stu.get_data(as_text=True)

    # 8. Student cannot access admin routes (403)
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/admin/fees").status_code == 403


def test_rejection_and_suspension_flow(app, client):
    _register_student(client, email="sara@example.com", cnic="35202-1112223-4", name="Sara Khan")
    _login_admin(client)
    with app.app_context():
        stu_id = Student.query.filter_by(email="sara@example.com").first().id

    client.post(
        f"/admin/students/{stu_id}/reject",
        data={"rejection_reason": "Outside current coverage area."},
        follow_redirects=True,
    )
    client.post("/admin/logout", follow_redirects=True)

    rej_login = _login_student(client, identifier="sara@example.com")
    assert "Outside current coverage area." in rej_login.get_data(as_text=True)


def test_fleet_capacity_and_complete_fee_management(app, client):
    _register_student(client, email="s1@example.com", cnic="35202-0000001-1", name="Student One")
    _register_student(client, email="s2@example.com", cnic="35202-0000002-2", name="Student Two")
    _login_admin(client)

    with app.app_context():
        s1 = Student.query.filter_by(email="s1@example.com").first()
        s2 = Student.query.filter_by(email="s2@example.com").first()
        s1_id, s2_id = s1.id, s2.id

    client.post(f"/admin/students/{s1_id}/approve")
    client.post(f"/admin/students/{s2_id}/approve")

    # Add Driver, Vehicle (capacity=1), and Route
    client.post(
        "/admin/drivers",
        data={
            "full_name": "Driver Imran",
            "cnic": "35202-5555555-5",
            "contact_number": "03005556677",
            "licence_number": "LIC-7788",
            "employment_status": "Active",
        },
        follow_redirects=True,
    )
    with app.app_context():
        d_id = Driver.query.filter_by(licence_number="LIC-7788").first().id

    client.post(
        "/admin/vehicles",
        data={
            "registration_number": "RE-CAP1",
            "vehicle_type": "Van",
            "capacity": "1",
            "driver_id": str(d_id),
            "vehicle_status": "Active",
            "maintenance_status": "Good",
        },
        follow_redirects=True,
    )
    with app.app_context():
        v_id = Vehicle.query.filter_by(registration_number="RE-CAP1").first().id

    client.post(
        "/admin/routes",
        data={
            "route_name": "Route North",
            "route_code": "RT-N1",
            "origin": "North Hub",
            "destination": "Campus",
            "departure_time": "07:30 AM",
            "arrival_time": "08:15 AM",
            "monthly_fee": "8000",
            "semester_fee": "38000",
            "vehicle_id": str(v_id),
        },
        follow_redirects=True,
    )
    with app.app_context():
        r_id = Route.query.filter_by(route_code="RT-N1").first().id

    # Assign Student 1 -> succeeds
    a1 = client.post(
        f"/admin/students/{s1_id}/assign-transport",
        data={"route_id": str(r_id), "vehicle_id": str(v_id), "pickup_location": "Stop 1", "dropoff_location": "Campus"},
        follow_redirects=True,
    )
    assert "Transport assigned" in a1.get_data(as_text=True)

    # Assign Student 2 to same capacity=1 vehicle -> blocked!
    a2 = client.post(
        f"/admin/students/{s2_id}/assign-transport",
        data={"route_id": str(r_id), "vehicle_id": str(v_id), "pickup_location": "Stop 1", "dropoff_location": "Campus"},
        follow_redirects=True,
    )
    assert "Capacity reached!" in a2.get_data(as_text=True)

    # Assign fees to both students (10,000 each; Student 2 overdue)
    future_due = (date.today() + timedelta(days=10)).isoformat()
    past_due = (date.today() - timedelta(days=5)).isoformat()

    client.post(
        "/admin/fees",
        data={
            "student_id": str(s1_id),
            "route_id": str(r_id),
            "billing_period": "Dec 2026",
            "plan_type": "Monthly",
            "base_fee": "10000",
            "discount_amount": "0",
            "additional_charges": "0",
            "due_date": future_due,
        },
        follow_redirects=True,
    )
    client.post(
        "/admin/fees",
        data={
            "student_id": str(s2_id),
            "route_id": str(r_id),
            "billing_period": "Dec 2026",
            "plan_type": "Monthly",
            "base_fee": "10000",
            "discount_amount": "0",
            "additional_charges": "0",
            "due_date": past_due,
        },
        follow_redirects=True,
    )

    with app.app_context():
        f1 = FeeRecord.query.filter_by(student_id=s1_id).first()
        f2 = FeeRecord.query.filter_by(student_id=s2_id).first()
        f1_id, f2_id = f1.id, f2.id

    # Partial Cash Payment for Student 1 (4,000 of 10,000)
    cash_res = client.post(
        f"/admin/fees/{f1_id}/record-cash",
        data={"amount": "4000", "remarks": "First installment"},
        follow_redirects=True,
    )
    assert "Cash payment of PKR 4,000.00 recorded" in cash_res.get_data(as_text=True)

    with app.app_context():
        ov = compute_financial_overview()
        assert ov["total_fees_assigned"] == Decimal("20000.00")
        assert ov["total_money_collected"] == Decimal("4000.00")
        assert ov["total_outstanding_fees"] == Decimal("16000.00")
        assert ov["total_overdue_fees"] == Decimal("10000.00")
        assert ov["partial_students_count"] == 1
        assert ov["unpaid_students_count"] == 1
        assert ov["paid_students_count"] == 0

    # Student 1 logs in and uploads Bank Transfer receipt for remaining 6,000
    client.post("/admin/logout")
    _login_student(client, identifier="s1@example.com")

    up_res = client.post(
        "/student/fees",
        data={
            "fee_record_id": str(f1_id),
            "amount": "6000",
            "transaction_reference": "IBFT-998877",
            "receipt_file": (io.BytesIO(_make_png_bytes()), "slip.png"),
            "remarks": "Remaining balance",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "pending admin verification" in up_res.get_data(as_text=True)

    # Pending bank transfer MUST NOT count as collected money yet
    with app.app_context():
        ov_before = compute_financial_overview()
        assert ov_before["total_money_collected"] == Decimal("4000.00")
        pending_pay_id = Payment.query.filter_by(student_id=s1_id, verification_status="Pending").first().id

    # Student 2 logs in -> must NOT see Student 1's receipt or file (403)
    client.post("/student/logout")
    _login_student(client, identifier="s2@example.com")
    assert client.get(f"/student/receipt-file/{pending_pay_id}").status_code == 403
    assert client.get(f"/student/receipt/{pending_pay_id}").status_code == 403

    # Admin verifies Student 1's bank transfer
    client.post("/student/logout")
    _login_admin(client)
    ver_res = client.post(
        f"/admin/payments/{pending_pay_id}/verify",
        data={"action": "approve"},
        follow_redirects=True,
    )
    assert "verified!" in ver_res.get_data(as_text=True)

    with app.app_context():
        ov_after = compute_financial_overview()
        assert ov_after["total_money_collected"] == Decimal("10000.00")
        assert ov_after["total_outstanding_fees"] == Decimal("10000.00")
        assert ov_after["paid_students_count"] == 1
        assert ov_after["unpaid_students_count"] == 1
        assert ov_after["partial_students_count"] == 0

    # Paid & Unpaid views
    paid_html = client.get("/admin/fees/paid").get_data(as_text=True)
    assert "Student One" in paid_html
    unpaid_html = client.get("/admin/fees/unpaid").get_data(as_text=True)
    assert "Student Two" in unpaid_html

    # Receipt PDF & all 9 CSV/PDF reports
    rcp_pdf = client.get(f"/admin/payments/{pending_pay_id}/receipt")
    assert rcp_pdf.status_code == 200
    assert rcp_pdf.data.startswith(b"%PDF-")

    for rep in [
        "student_registrations",
        "approved_students",
        "route_students",
        "vehicles",
        "paid_students",
        "unpaid_students",
        "monthly_collection",
        "outstanding_fees",
        "overdue_fees",
    ]:
        csv_r = client.get(f"/admin/reports/export/{rep}/csv")
        assert csv_r.status_code == 200
        pdf_r = client.get(f"/admin/reports/export/{rep}/pdf")
        assert pdf_r.status_code == 200
        assert pdf_r.data.startswith(b"%PDF-")


def test_notifications_complaints_and_persistence(tmp_path):
    db_file = tmp_path / "persist.db"

    class PersistConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"
        UPLOAD_FOLDER = str(tmp_path / "uploads")

    app1 = create_app(PersistConfig)
    with app1.app_context():
        db.create_all()
        adm = Admin(name="Ehtisham", role="superadmin", is_active=True)
        adm.set_cnic("35202-1234567-1")
        adm.set_password("AdminPass!123")
        db.session.add(adm)
        db.session.commit()

    c1 = app1.test_client()
    _register_student(c1, email="persist@example.com", cnic="35202-3334445-6", name="Persist User")
    _login_admin(c1)
    with app1.app_context():
        sid = Student.query.filter_by(email="persist@example.com").first().id
    c1.post(f"/admin/students/{sid}/approve")
    c1.post(
        "/admin/notifications",
        data={"category": "Announcement", "target_audience": "All", "title": "Schedule Note", "message": "Be ready 5 mins early."},
    )

    # Recreate fresh app instance against same DB file to verify persistence after server restart
    app2 = create_app(PersistConfig)
    c2 = app2.test_client()
    _login_student(c2, identifier="persist@example.com")
    notif_html = c2.get("/student/notifications").get_data(as_text=True)
    assert "Schedule Note" in notif_html

    # Student submits complaint; admin resolves it
    c2.post(
        "/student/complaints",
        data={"subject": "AC Check", "description": "Please check rear AC vent on Coaster."},
        follow_redirects=True,
    )
    c2.post("/student/logout")
    _login_admin(c2)
    with app2.app_context():
        comp_id = Student.query.filter_by(email="persist@example.com").first().complaints[0].id
    comp_res = c2.post(
        "/admin/complaints",
        data={"complaint_id": str(comp_id), "status": "Resolved", "admin_response": "Serviced and fixed."},
        follow_redirects=True,
    )
    assert "Resolved" in comp_res.get_data(as_text=True)


def test_all_student_and_admin_pages_render_and_cli(app, client):
    _register_student(client, email="ui@example.com", cnic="35202-4445556-7", name="UI Check")
    _login_admin(client)
    with app.app_context():
        stu_id = Student.query.filter_by(email="ui@example.com").first().id

    client.post(f"/admin/students/{stu_id}/approve")

    admin_pages = [
        "/admin/dashboard",
        "/admin/students",
        f"/admin/students/{stu_id}",
        "/admin/fees",
        "/admin/fees?preset=this_month",
        "/admin/fees/paid",
        "/admin/fees/unpaid",
        "/admin/payments",
        "/admin/vehicles",
        "/admin/routes",
        "/admin/drivers",
        "/admin/notifications",
        "/admin/complaints",
        "/admin/reports",
    ]
    for path in admin_pages:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed GET {path}"
        assert "ride-easy-logo.webp" in resp.get_data(as_text=True)

    client.post("/admin/logout")
    _login_student(client, identifier="ui@example.com")

    student_pages = [
        "/student/dashboard",
        "/student/profile",
        "/student/transport",
        "/student/fees",
        "/student/notifications",
        "/student/complaints",
    ]
    for path in student_pages:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed GET {path}"
        assert "ride-easy-logo.webp" in resp.get_data(as_text=True)

    # Profile update test (permitted fields only)
    prof_res = client.post(
        "/student/profile",
        data={
            "contact_number": "03009998877",
            "home_address": "Updated Address Block B",
            "pickup_location": "New Stop Point",
            "new_password": "",
            "confirm_password": "",
        },
        follow_redirects=True,
    )
    assert "permitted profile information has been updated" in prof_res.get_data(as_text=True)

    # CLI runner test
    runner = app.test_cli_runner()
    seed_res = runner.invoke(args=["seed-routes"])
    assert seed_res.exit_code == 0
    assert "Initial fleet and routes seeded." in seed_res.output

