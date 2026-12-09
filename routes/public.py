from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_wtf import FlaskForm
from wtforms import EmailField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional

from database import db
from models import ContactMessage, Route, Vehicle
from utilities.security import is_valid_phone

public_bp = Blueprint("public", __name__)


class ContactForm(FlaskForm):
    sender_name = StringField("Your Name", validators=[DataRequired(), Length(min=2, max=120)])
    sender_phone = StringField("Contact Number", validators=[DataRequired(), Length(min=10, max=20)])
    sender_email = EmailField("Email (Optional)", validators=[Optional(), Email(), Length(max=160)])
    subject = StringField("Subject", validators=[DataRequired(), Length(min=3, max=180)])
    message = TextAreaField("Message", validators=[DataRequired(), Length(min=5, max=1000)])
    submit = SubmitField("Send Inquiry")

    def validate_sender_phone(self, field):
        from wtforms.validators import ValidationError

        if not is_valid_phone(field.data):
            raise ValidationError("Please enter a valid contact number.")


@public_bp.route("/")
def index():
    routes_count = Route.query.filter_by(is_active=True).count()
    vehicles_count = Vehicle.query.filter_by(vehicle_status="Active").count()
    featured_routes = Route.query.filter_by(is_active=True).order_by(Route.route_name.asc()).limit(3).all()
    return render_template(
        "public/index.html",
        routes_count=routes_count,
        vehicles_count=vehicles_count,
        featured_routes=featured_routes,
    )


@public_bp.route("/about")
def about():
    return render_template("public/about.html")


@public_bp.route("/services")
def services():
    return render_template("public/services.html")


@public_bp.route("/routes")
def routes_page():
    q = (request.args.get("q") or "").strip().lower()
    active_routes = Route.query.filter_by(is_active=True).order_by(Route.route_name.asc()).all()
    if q:
        active_routes = [
            r
            for r in active_routes
            if q in r.route_name.lower()
            or q in r.origin.lower()
            or q in r.destination.lower()
            or any(q in s.stop_name.lower() for s in r.stops)
        ]
    return render_template("public/routes.html", routes=active_routes, search_query=q)


@public_bp.route("/fee-structure")
def fee_structure():
    active_routes = Route.query.filter_by(is_active=True).order_by(Route.route_name.asc()).all()
    return render_template("public/fee_structure.html", routes=active_routes)


@public_bp.route("/contact", methods=["GET", "POST"])
def contact():
    form = ContactForm()
    if form.validate_on_submit():
        msg = ContactMessage(
            sender_name=form.sender_name.data.strip(),
            sender_phone=form.sender_phone.data.strip(),
            sender_email=(form.sender_email.data or "").strip().lower() or None,
            subject=form.subject.data.strip(),
            message=form.message.data.strip(),
        )
        db.session.add(msg)
        db.session.commit()
        flash("Thank you for contacting Ride Easy. Your message has been received.", "success")
        return redirect(url_for("public.contact"))
    return render_template("public/contact.html", form=form)
