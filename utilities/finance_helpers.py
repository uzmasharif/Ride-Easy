"""Shared financial calculations and analytics helpers for admin-only reporting."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func

from database import db
from models import FeeRecord, Payment, Route, Student, TransportAssignment


def compute_financial_overview(
    start_date: date | None = None,
    end_date: date | None = None,
    route_id: int | None = None,
    institution: str | None = None,
) -> dict:
    """
    Compute exact financial metrics per Section 12F rules:
    - Total Money Collected = Sum of all verified payments.
    - Total Outstanding Fees = Sum of all students' remaining balances.
    - Total Fees Assigned = Sum of all assigned fee amounts.
    - Paid Students = Students whose remaining balance is zero and assigned fee has been paid.
    - Unpaid Students = Students with zero verified payments (and assigned fee > 0).
    - Partially Paid Students = Students with some verified payment but an outstanding balance.
    - Overdue Fees = Outstanding balances whose payment due date has passed.
    """
    today = date.today()

    fee_query = FeeRecord.query.join(Student, FeeRecord.student_id == Student.id)
    if route_id:
        fee_query = fee_query.filter(FeeRecord.route_id == route_id)
    if institution:
        fee_query = fee_query.filter(func.lower(Student.institution_name).contains(institution.lower()))
    if start_date:
        fee_query = fee_query.filter(FeeRecord.created_at >= datetime.combine(start_date, datetime.min.time()))
    if end_date:
        fee_query = fee_query.filter(FeeRecord.created_at <= datetime.combine(end_date, datetime.max.time()))

    fee_records = fee_query.all()
    for fr in fee_records:
        fr.recalculate(reference_date=today)

    payment_query = Payment.query.join(Student, Payment.student_id == Student.id).filter(
        Payment.verification_status == "Verified"
    )
    if route_id:
        payment_query = payment_query.join(FeeRecord, Payment.fee_record_id == FeeRecord.id).filter(
            FeeRecord.route_id == route_id
        )
    if institution:
        payment_query = payment_query.filter(func.lower(Student.institution_name).contains(institution.lower()))
    if start_date:
        payment_query = payment_query.filter(Payment.payment_date >= datetime.combine(start_date, datetime.min.time()))
    if end_date:
        payment_query = payment_query.filter(Payment.payment_date <= datetime.combine(end_date, datetime.max.time()))

    verified_payments = payment_query.all()

    total_fees_assigned = sum((Decimal(str(f.total_fee)) for f in fee_records), Decimal("0.00"))
    total_money_collected = sum((Decimal(str(p.amount)) for p in verified_payments), Decimal("0.00"))
    total_outstanding_fees = sum((Decimal(str(f.remaining_amount)) for f in fee_records), Decimal("0.00"))
    total_overdue_fees = sum(
        (Decimal(str(f.remaining_amount)) for f in fee_records if Decimal(str(f.remaining_amount)) > 0 and f.due_date < today),
        Decimal("0.00"),
    )

    # Group by student so student counts reflect unique students accurately
    per_student: dict[int, dict] = {}
    for fr in fee_records:
        entry = per_student.setdefault(
            fr.student_id,
            {"total": Decimal("0.00"), "paid": Decimal("0.00"), "remaining": Decimal("0.00")},
        )
        entry["total"] += Decimal(str(fr.total_fee))
        entry["paid"] += Decimal(str(fr.paid_amount))
        entry["remaining"] += Decimal(str(fr.remaining_amount))

    paid_students_count = 0
    unpaid_students_count = 0
    partial_students_count = 0

    for stats in per_student.values():
        if stats["remaining"] == Decimal("0.00") and stats["total"] > Decimal("0.00"):
            paid_students_count += 1
        elif stats["paid"] == Decimal("0.00") and stats["total"] > Decimal("0.00"):
            unpaid_students_count += 1
        elif stats["paid"] > Decimal("0.00") and stats["remaining"] > Decimal("0.00"):
            partial_students_count += 1

    total_students_count = Student.query.count()

    return {
        "total_fees_assigned": total_fees_assigned,
        "total_money_collected": total_money_collected,
        "total_outstanding_fees": total_outstanding_fees,
        "total_overdue_fees": total_overdue_fees,
        "paid_students_count": paid_students_count,
        "unpaid_students_count": unpaid_students_count,
        "partial_students_count": partial_students_count,
        "total_students_count": total_students_count,
        "fee_records_count": len(fee_records),
    }


def compute_chart_series() -> dict:
    """Build Chart.js datasets for monthly fee collection, paid vs unpaid, and route-wise collection."""
    # Last 6 months collection (Python aggregation for cross-DB SQLite/PostgreSQL consistency)
    today = date.today()
    month_buckets = []
    y, m = today.year, today.month
    for _ in range(6):
        month_buckets.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    month_buckets.reverse()

    month_labels = [date(yr, mo, 1).strftime("%b %Y") for yr, mo in month_buckets]
    monthly_totals = {key: Decimal("0.00") for key in month_buckets}

    verified_payments = Payment.query.filter_by(verification_status="Verified").all()
    for p in verified_payments:
        dt = p.payment_date
        key = (dt.year, dt.month)
        if key in monthly_totals:
            monthly_totals[key] += Decimal(str(p.amount))

    monthly_values = [float(monthly_totals[key]) for key in month_buckets]

    # Route-wise collection & outstanding
    routes = Route.query.order_by(Route.route_name.asc()).all()
    route_labels = []
    route_collected = []
    route_outstanding = []
    for r in routes:
        route_labels.append(r.route_name)
        r_fees = FeeRecord.query.filter_by(route_id=r.id).all()
        collected = sum((float(f.paid_amount) for f in r_fees), 0.0)
        outstanding = sum((float(f.remaining_amount) for f in r_fees), 0.0)
        route_collected.append(collected)
        route_outstanding.append(outstanding)

    overview = compute_financial_overview()

    return {
        "month_labels": month_labels,
        "monthly_values": monthly_values,
        "paid_vs_unpaid": [
            overview["paid_students_count"],
            overview["partial_students_count"],
            overview["unpaid_students_count"],
        ],
        "route_labels": route_labels,
        "route_collected": route_collected,
        "route_outstanding": route_outstanding,
    }


def parse_date_filter(preset: str | None, start_str: str | None, end_str: str | None) -> tuple[date | None, date | None]:
    """Convert filter preset (today, this_month, prev_month, custom) into date range."""
    today = date.today()
    if preset == "today":
        return today, today
    if preset == "this_month":
        first = today.replace(day=1)
        return first, today
    if preset == "prev_month":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return first_prev, last_prev
    if preset == "custom":
        s = date.fromisoformat(start_str) if start_str else None
        e = date.fromisoformat(end_str) if end_str else None
        return s, e
    return None, None


def generate_receipt_number() -> str:
    """Generate unique verified receipt number."""
    year = date.today().year
    seq = Payment.query.filter(Payment.receipt_number.isnot(None)).count() + 1
    while True:
        candidate = f"RCP-{year}-{seq:05d}"
        if not Payment.query.filter_by(receipt_number=candidate).first():
            return candidate
        seq += 1
