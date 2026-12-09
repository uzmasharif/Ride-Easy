from datetime import datetime, timezone
from database import db
from utilities.security import decrypt_sensitive, encrypt_sensitive, format_cnic, hash_cnic, mask_cnic, normalize_cnic


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Driver(db.Model):
    """Driver profile with protected CNIC and driving licence."""

    __tablename__ = "drivers"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False, index=True)
    cnic_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    cnic_masked = db.Column(db.String(32), nullable=False)
    cnic_encrypted = db.Column(db.Text, nullable=False)
    contact_number = db.Column(db.String(30), nullable=False)
    licence_number = db.Column(db.String(60), unique=True, nullable=False, index=True)
    employment_status = db.Column(db.String(30), nullable=False, default="Active")
    # Active, On Leave, Inactive
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    vehicles = db.relationship("Vehicle", back_populates="driver")

    def set_cnic(self, raw_cnic: str) -> None:
        formatted = format_cnic(normalize_cnic(raw_cnic))
        self.cnic_hash = hash_cnic(raw_cnic)
        self.cnic_masked = mask_cnic(raw_cnic)
        self.cnic_encrypted = encrypt_sensitive(formatted)

    def get_decrypted_cnic(self) -> str:
        return decrypt_sensitive(self.cnic_encrypted)

    def __repr__(self) -> str:
        return f"<Driver {self.full_name}>"


class Vehicle(db.Model):
    """Transport fleet vehicle with capacity enforcement."""

    __tablename__ = "vehicles"

    id = db.Column(db.Integer, primary_key=True)
    registration_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    vehicle_type = db.Column(db.String(30), nullable=False)  # Bus, Van, Coaster
    capacity = db.Column(db.Integer, nullable=False)
    driver_id = db.Column(db.Integer, db.ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True)
    driver_name = db.Column(db.String(150), nullable=True)
    driver_contact = db.Column(db.String(30), nullable=True)
    vehicle_status = db.Column(db.String(30), nullable=False, default="Active")
    # Active, Inactive, Maintenance
    maintenance_status = db.Column(db.String(40), nullable=False, default="Good")
    # Good, Scheduled, In Service, Needs Attention
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    driver = db.relationship("Driver", back_populates="vehicles")
    routes = db.relationship("Route", back_populates="vehicle")
    assignments = db.relationship("TransportAssignment", back_populates="vehicle")

    @property
    def effective_driver_name(self) -> str:
        if self.driver:
            return self.driver.full_name
        return self.driver_name or "Unassigned"

    @property
    def effective_driver_contact(self) -> str:
        if self.driver:
            return self.driver.contact_number
        return self.driver_contact or "N/A"

    @property
    def assigned_students_count(self) -> int:
        return sum(1 for a in self.assignments if a.status == "Active")

    @property
    def available_seats(self) -> int:
        return max(0, self.capacity - self.assigned_students_count)

    def has_seat_available(self, excluding_student_id: int | None = None) -> bool:
        count = sum(
            1 for a in self.assignments
            if a.status == "Active" and a.student_id != excluding_student_id
        )
        return count < self.capacity

    def __repr__(self) -> str:
        return f"<Vehicle {self.registration_number} ({self.vehicle_type})>"


class Route(db.Model):
    """Transport route with pickup stops, timings, and fee tiers."""

    __tablename__ = "routes"

    id = db.Column(db.Integer, primary_key=True)
    route_name = db.Column(db.String(150), unique=True, nullable=False, index=True)
    route_code = db.Column(db.String(30), unique=True, nullable=False, index=True)
    origin = db.Column(db.String(150), nullable=False)
    destination = db.Column(db.String(150), nullable=False)
    departure_time = db.Column(db.String(30), nullable=False)
    arrival_time = db.Column(db.String(30), nullable=False)
    monthly_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    semester_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    description = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    vehicle = db.relationship("Vehicle", back_populates="routes")
    stops = db.relationship(
        "RouteStop",
        back_populates="route",
        order_by="RouteStop.stop_order.asc()",
        cascade="all, delete-orphan",
    )
    assignments = db.relationship("TransportAssignment", back_populates="route")
    fee_records = db.relationship("FeeRecord", back_populates="route")

    @property
    def active_students_count(self) -> int:
        return sum(1 for a in self.assignments if a.status == "Active")

    def __repr__(self) -> str:
        return f"<Route {self.route_code}: {self.route_name}>"


class RouteStop(db.Model):
    """Individual pickup/drop-off stop along a route."""

    __tablename__ = "route_stops"

    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.Integer, db.ForeignKey("routes.id", ondelete="CASCADE"), nullable=False, index=True)
    stop_name = db.Column(db.String(150), nullable=False)
    stop_type = db.Column(db.String(20), nullable=False, default="Pickup")  # Pickup, Drop-off, Both
    pickup_time = db.Column(db.String(30), nullable=True)
    stop_order = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    route = db.relationship("Route", back_populates="stops")

    def __repr__(self) -> str:
        return f"<RouteStop {self.stop_name} (Order {self.stop_order})>"


class TransportAssignment(db.Model):
    """Links an approved student to a route and vehicle."""

    __tablename__ = "transport_assignments"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), unique=True, nullable=False)
    route_id = db.Column(db.Integer, db.ForeignKey("routes.id", ondelete="RESTRICT"), nullable=False, index=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id", ondelete="RESTRICT"), nullable=False, index=True)
    pickup_location = db.Column(db.String(180), nullable=False)
    dropoff_location = db.Column(db.String(180), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="Active", index=True)
    # Active, Suspended, Cancelled
    assigned_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    assigned_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    student = db.relationship("Student", back_populates="transport_assignment")
    route = db.relationship("Route", back_populates="assignments")
    vehicle = db.relationship("Vehicle", back_populates="assignments")
    assigned_by = db.relationship("Admin", foreign_keys=[assigned_by_admin_id])

    def __repr__(self) -> str:
        return f"<TransportAssignment student={self.student_id} route={self.route_id}>"
