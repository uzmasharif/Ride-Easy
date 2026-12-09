import os
from pathlib import Path
import click
from flask import Flask, render_template
from sqlalchemy import func

from config import Config
from database import csrf, db, login_manager
from models import Admin, Driver, Route, RouteStop, Student, Vehicle
from utilities.security import is_valid_cnic


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.student_login"
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id: str):
        if not user_id or ":" not in user_id:
            return None
        kind, raw_pk = user_id.split(":", 1)
        try:
            pk = int(raw_pk)
        except ValueError:
            return None
        if kind == "admin":
            return db.session.get(Admin, pk)
        if kind == "student":
            return db.session.get(Student, pk)
        return None

    # Register blueprints
    from auth.routes import auth_bp
    from routes.admin import admin_bp
    from routes.public import public_bp
    from routes.student import student_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)

    @app.context_processor
    def inject_brand_constants():
        return {
            "brand": {
                "name": app.config["BUSINESS_NAME"],
                "identity": app.config["BRAND_IDENTITY"],
                "tagline": app.config["TAGLINE"],
                "ceo": app.config["CEO_NAME"],
                "emergency": app.config["EMERGENCY_CONTACT"],
            }
        }

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(_err):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    # Ensure tables exist when app boots
    with app.app_context():
        db.create_all()

    # CLI commands for secure deployment & admin creation
    @app.cli.command("init-db")
    def init_db_cmd():
        """Initialize database tables."""
        db.create_all()
        click.echo("Database tables created.")

    @app.cli.command("create-admin")
    @click.option("--name", envvar="ADMIN_NAME", prompt="Admin Name", help="Unique administrator login name")
    @click.option("--cnic", envvar="ADMIN_CNIC", prompt="Admin CNIC (13 digits)", help="Administrator CNIC")
    @click.option("--password", envvar="ADMIN_PASSWORD", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin_cmd(name: str, cnic: str, password: str):
        """Create an authorized Admin account securely (no public admin registration)."""
        if not is_valid_cnic(cnic):
            raise click.ClickException("CNIC must contain exactly 13 digits.")
        if len(password) < 8:
            raise click.ClickException("Password must be at least 8 characters.")

        existing = Admin.query.filter(func.lower(Admin.name) == name.strip().lower()).first()
        if existing:
            existing.set_cnic(cnic)
            existing.set_password(password)
            existing.is_active = True
            db.session.commit()
            click.echo(f"Updated existing admin account '{existing.name}'.")
            return

        admin = Admin(name=name.strip(), role="superadmin", is_active=True)
        admin.set_cnic(cnic)
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Created admin account '{admin.name}' successfully.")

    @app.cli.command("seed-routes")
    def seed_routes_cmd():
        """Optionally seed initial fleet & routes for quick evaluation."""
        if Route.query.count() > 0:
            click.echo("Routes already exist. Skipping fleet seed.")
            return

        d1 = Driver(full_name="Tariq Mahmood", contact_number="03001112233", licence_number="LHR-99210", employment_status="Active")
        d1.set_cnic("35202-4455667-1")
        d2 = Driver(full_name="Kamran Raza", contact_number="03004445566", licence_number="LHR-88321", employment_status="Active")
        d2.set_cnic("35202-7788990-3")
        db.session.add_all([d1, d2])
        db.session.flush()

        v1 = Vehicle(
            registration_number="RE-101-COASTER",
            vehicle_type="Coaster",
            capacity=24,
            driver_id=d1.id,
            driver_name=d1.full_name,
            driver_contact=d1.contact_number,
            vehicle_status="Active",
            maintenance_status="Good",
        )
        v2 = Vehicle(
            registration_number="RE-204-VAN",
            vehicle_type="Van",
            capacity=14,
            driver_id=d2.id,
            driver_name=d2.full_name,
            driver_contact=d2.contact_number,
            vehicle_status="Active",
            maintenance_status="Good",
        )
        db.session.add_all([v1, v2])
        db.session.flush()

        r1 = Route(
            route_name="Route A – Main University Express",
            route_code="RT-A1",
            origin="Central City Hub",
            destination="University Campus Gate 1",
            departure_time="07:30 AM",
            arrival_time="08:15 AM",
            monthly_fee=7500,
            semester_fee=36000,
            vehicle_id=v1.id,
            is_active=True,
            description="Direct morning & afternoon service covering major residential stops to university campuses.",
        )
        r2 = Route(
            route_name="Route B – College & School Link",
            route_code="RT-B2",
            origin="Model Town Stop",
            destination="Education Complex",
            departure_time="07:15 AM",
            arrival_time="07:55 AM",
            monthly_fee=6000,
            semester_fee=29000,
            vehicle_id=v2.id,
            is_active=True,
            description="Safe, punctual pick-and-drop route tailored for college and school students.",
        )
        db.session.add_all([r1, r2])
        db.session.flush()

        db.session.add_all([
            RouteStop(route_id=r1.id, stop_name="Central City Hub", stop_type="Pickup", pickup_time="07:30 AM", stop_order=1),
            RouteStop(route_id=r1.id, stop_name="Main Boulevard Chowk", stop_type="Pickup", pickup_time="07:45 AM", stop_order=2),
            RouteStop(route_id=r1.id, stop_name="University Campus Gate 1", stop_type="Drop-off", pickup_time="08:15 AM", stop_order=3),
            RouteStop(route_id=r2.id, stop_name="Model Town Stop", stop_type="Pickup", pickup_time="07:15 AM", stop_order=1),
            RouteStop(route_id=r2.id, stop_name="Garden Block Crossing", stop_type="Pickup", pickup_time="07:32 AM", stop_order=2),
            RouteStop(route_id=r2.id, stop_name="Education Complex", stop_type="Drop-off", pickup_time="07:55 AM", stop_order=3),
        ])
        db.session.commit()
        click.echo("Initial fleet and routes seeded.")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_ENV") == "development")
