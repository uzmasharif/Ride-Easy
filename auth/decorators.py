from functools import wraps
from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, logout_user


def admin_required(f):
    """Allow access exclusively to authenticated Admin accounts."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please sign in with your administrator credentials.", "warning")
            return redirect(url_for("auth.admin_login", next=request.path))
        if not getattr(current_user, "is_admin", False):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def student_required(f):
    """Allow access exclusively to approved, active Student accounts."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please sign in to access your student portal.", "warning")
            return redirect(url_for("auth.student_login", next=request.path))
        if getattr(current_user, "is_admin", False):
            abort(403)
        if getattr(current_user, "status", None) != "Approved" or not current_user.is_active:
            logout_user()
            flash("Your student account is not active for portal access.", "danger")
            return redirect(url_for("auth.student_login"))
        return f(*args, **kwargs)
    return decorated
