"""CSV and PDF report and receipt generation utilities."""

import csv
import io
from datetime import datetime, timezone

from flask import Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def make_csv_response(filename: str, headers: list[str], rows: list[list]) -> Response:
    """Stream a UTF-8 CSV download response."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    output = buf.getvalue()
    return Response(
        output,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def make_pdf_table_response(
    filename: str,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list],
    summary_lines: list[str] | None = None,
) -> Response:
    """Generate a branded Ride Easy PDF report with tabular data."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RideEasyTitle",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#D71920"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "RideEasySub",
        parent=styles["Normal"],
        fontSize=9.5,
        textColor=colors.HexColor("#333333"),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "Cell",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
    )

    elements = [
        Paragraph(f"RIDE EASY – PICK &amp; DROP SERVICE | {title}", title_style),
        Paragraph(
            f"{subtitle} &nbsp;&bull;&nbsp; Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
            "&nbsp;&bull;&nbsp; Emergency Contact: 03554241097",
            sub_style,
        ),
    ]

    if summary_lines:
        for line in summary_lines:
            elements.append(Paragraph(line, sub_style))
        elements.append(Spacer(1, 4))

    table_data = [[Paragraph(f"<b>{h}</b>", cell_style) for h in headers]]
    for row in rows:
        table_data.append([Paragraph(str(val if val is not None else "-"), cell_style) for val in row])

    if len(table_data) == 1:
        table_data.append([Paragraph("No records found.", cell_style)] + [Paragraph("", cell_style)] * (len(headers) - 1))

    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111111")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CCCCCC")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F8F8")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(table)
    doc.build(elements)

    pdf_bytes = buf.getvalue()
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def make_payment_receipt_pdf(payment) -> Response:
    """Generate a single-page official verified fee payment receipt PDF."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )
    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        "ReceiptHeader",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#D71920"),
        spaceAfter=2,
    )
    sub_style = ParagraphStyle(
        "ReceiptSub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#111111"),
        spaceAfter=14,
    )

    student = payment.student
    fee = payment.fee_record
    route_name = fee.route.route_name if fee and fee.route else "Assigned Route"

    elements = [
        Paragraph("RIDE EASY – PICK &amp; DROP SERVICE", header_style),
        Paragraph("Official Verified Fee Payment Receipt &nbsp;|&nbsp; Emergency Contact: 03554241097", sub_style),
        Spacer(1, 6),
    ]

    details = [
        ["Receipt Number", payment.receipt_number or f"PENDING-{payment.id}"],
        ["Verification Status", payment.verification_status],
        ["Student Name", student.full_name],
        ["Registration ID", student.registration_id],
        ["Institution", f"{student.institution_name} ({student.institution_type})"],
        ["Route", route_name],
        ["Billing Period / Plan", f"{fee.billing_period} ({fee.plan_type})"],
        ["Payment Date", payment.payment_date.strftime("%Y-%m-%d %H:%M")],
        ["Payment Method", payment.payment_method],
        ["Transaction Reference", payment.transaction_reference or "N/A"],
        ["Amount Paid", f"PKR {payment.amount:,.2f}"],
        ["Total Fee Assigned", f"PKR {fee.total_fee:,.2f}"],
        ["Total Paid to Date", f"PKR {fee.paid_amount:,.2f}"],
        ["Remaining Balance", f"PKR {fee.remaining_amount:,.2f}"],
    ]

    t = Table(details, colWidths=[65 * mm, 100 * mm])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F5F5F5")),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#111111")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#DDDDDD")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elements.append(t)
    elements.append(Spacer(1, 18))
    elements.append(
        Paragraph(
            "<i>Note: This receipt is system-generated by Ride Easy – Pick &amp; Drop Service (CEO: Ehtisham). "
            "Only payments verified by administration count toward cleared balances.</i>",
            styles["Normal"],
        )
    )
    doc.build(elements)

    return Response(
        buf.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="receipt_{payment.receipt_number or payment.id}.pdf"'},
    )
