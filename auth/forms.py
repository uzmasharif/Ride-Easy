from flask_wtf import FlaskForm
from wtforms import PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Length, ValidationError

from utilities.security import is_valid_cnic, is_valid_phone


class StudentRegistrationForm(FlaskForm):
    full_name = StringField("Full Name", validators=[DataRequired(), Length(min=2, max=150)])
    father_name = StringField("Father's Name", validators=[DataRequired(), Length(min=2, max=150)])
    cnic = StringField(
        "CNIC / B-Form Number",
        validators=[DataRequired(), Length(min=13, max=20)],
    )
    institution_name = StringField("Institution Name", validators=[DataRequired(), Length(min=2, max=180)])
    institution_type = SelectField(
        "Institution Type",
        choices=[("", "Select Institution Type"), ("University", "University"), ("College", "College"), ("School", "School")],
        validators=[DataRequired()],
    )
    department = StringField("Department", validators=[DataRequired(), Length(min=2, max=120)])
    semester_class = StringField("Semester / Class", validators=[DataRequired(), Length(min=1, max=80)])
    contact_number = StringField("Contact Number", validators=[DataRequired(), Length(min=10, max=20)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=160)])
    home_address = TextAreaField("Home Address", validators=[DataRequired(), Length(min=5, max=400)])
    pickup_location = StringField("Pickup Location", validators=[DataRequired(), Length(min=2, max=180)])
    destination = StringField("Destination", validators=[DataRequired(), Length(min=2, max=180)])
    preferred_plan = SelectField(
        "Preferred Transport Plan",
        choices=[("", "Select Transport Plan"), ("Monthly", "Monthly"), ("Semester", "Semester")],
        validators=[DataRequired()],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8, max=128, message="Password must be at least 8 characters long.")],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Submit Registration")

    def validate_cnic(self, field):
        if not is_valid_cnic(field.data):
            raise ValidationError("Please enter a valid 13-digit CNIC / B-Form number (e.g., 35202-1234567-1).")

    def validate_contact_number(self, field):
        if not is_valid_phone(field.data):
            raise ValidationError("Please enter a valid contact number (10-15 digits).")


class StudentLoginForm(FlaskForm):
    identifier = StringField("Email or Registration ID", validators=[DataRequired(), Length(min=3, max=160)])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign In to Student Portal")


class AdminLoginForm(FlaskForm):
    admin_name = StringField("Admin Name", validators=[DataRequired(), Length(min=2, max=120)])
    cnic = StringField("CNIC", validators=[DataRequired(), Length(min=13, max=20)])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Sign In to Admin Portal")

    def validate_cnic(self, field):
        if not is_valid_cnic(field.data):
            raise ValidationError("Enter a valid 13-digit CNIC number.")
