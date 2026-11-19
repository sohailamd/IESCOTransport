import re
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.hashers import check_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.conf import settings
from django.forms.models import model_to_dict
from django.core.serializers.json import DjangoJSONEncoder
from cryptography.fernet import Fernet
import json
import os

def setting(key, default):
    from .models import Setting
    return next(iter(Setting.objects.filter(key=key).values_list("value", flat=True)[:1]), default)

def crypt():
    return Fernet(os.environ["TMS_DATA_KEY"].encode())

def encrypt(value):
    return crypt().encrypt(value.encode()).decode() if value else ""

def decrypt(value):
    return crypt().decrypt(value.encode()).decode() if value else ""

def snapshot(obj):
    if not obj:
        return {}
    fields = model_to_dict(obj, exclude=["file","cnic","phone","otp_secret","password_hash"])
    return json.loads(json.dumps(fields, cls=DjangoJSONEncoder))

def audit(request, action, obj=None, old=None, new=None):
    from .models import Audit
    Audit.objects.create(
        user=request.user.get_username() or "Anonymous",
        ip_address=request.META.get("REMOTE_ADDR",""),
        user_agent=request.META.get("HTTP_USER_AGENT","")[:500],
        action=action, record_type=type(obj).__name__ if obj else "",
        record_id=str(obj.pk) if obj and obj.pk else "",
        old_value=old or {}, new_value=new if new is not None else snapshot(obj),
        request_path=request.path[:300],
    )

class PasswordPolicy:
    def validate(self, password, user=None):
        from .models import PasswordHistory
        minimum = setting("password_length", 12)
        if len(password) < minimum or not all(re.search(pattern,password) for pattern in (r"[a-z]",r"[A-Z]",r"[0-9]",r"[^\w\s]")):
            raise ValidationError(self.get_help_text())
        if user and user.get_username().casefold() in password.casefold():
            raise ValidationError("Choose a password that excludes your username.")
        if user and user.pk:
            hashes = PasswordHistory.objects.filter(user=user).order_by("-created_at").values_list("password_hash",flat=True)[:setting("password_history",5)-1]
            if user.check_password(password) or any(check_password(password, value) for value in hashes):
                raise ValidationError("Choose a password you have not used recently.")

    def get_help_text(self):
        return f'Use at least {setting("password_length", 12)} characters with uppercase, lowercase, digits and symbols.'

FLEET_VIEW_ROUTES = {
    "dashboard", "vehicle_list", "vehicle", "attachment", "search", "offices",
    "transfers", "reminders", "reports", "auction_list", "ai_search", "depreciation_calculations",
}
FLEET_EDITOR_ROUTES = {
    "vehicle_new", "vehicle_edit", "vehicle_bulk_edit", "vehicle_action", "archive",
    "bulk_transfer", "bulk_transfer_step", "office_new", "office_edit", "transfer_step", "complete", "auction_edit", "auction_select",
}


def fleet_role(user):
    from .models import SecurityProfile

    if not user.is_authenticated or not user.is_active:
        return ""
    if user.is_superuser:
        return "administrator"
    return SecurityProfile.objects.filter(user=user).values_list("fleet_role", flat=True).first() or ""


def fleet_mfa_required(user):
    policy = setting("mfa", "admin")
    return policy == "everyone" or (policy == "admin" and user.is_superuser)


class AccessGate:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .models import SecurityProfile
        path = request.path
        public = path in ("/login/","/assets/app.css","/assets/app.js")
        now = int(timezone.now().timestamp())
        if not public:
            role = fleet_role(request.user)
            if not role:
                if request.user.is_authenticated:
                    logout(request)
                return redirect("/login/")
            if request.session.get("fleet_signin_role", role) != role:
                logout(request)
                return redirect("/login/")
            request.fleet_role = role
            request.fleet_can_edit = role in ("administrator", "editor")
            if role != "administrator":
                try:
                    match = resolve(request.path_info)
                    route = match.url_name
                except Resolver404:
                    route = None
                if route not in {"password", "mfa", "mfa_qr", "signout"}:
                    permitted = (route in FLEET_VIEW_ROUTES
                                 and (request.method in ("GET", "HEAD") or route in {"reports", "vehicle", "offices", "vehicle_list", "ai_search"}))
                    if role == "editor":
                        permitted = permitted or route in FLEET_EDITOR_ROUTES or route == "vehicle_list"
                    if route == "vehicle_action" and request.method in ("GET", "HEAD"):
                        permitted = permitted or match.kwargs.get("action") in ("fuel", "inspection")
                    if route is not None and not permitted:
                        raise PermissionDenied
            started = request.session.get("started",now)
            activity = request.session.get("activity",now)
            if now-started >= setting("absolute_hours",8)*3600 or now-activity >= setting("idle_minutes",15)*60:
                audit(request,"Session expired")
                from .navigation import logout_and_remember
                logout_and_remember(request)
                return redirect("/login/")
            request.session["activity"] = now
            if path not in ("/logout/","/account/password/","/account/mfa/","/account/mfa/qr/"):
                profile, _ = SecurityProfile.objects.get_or_create(user=request.user)
                expiry = setting("password_expiry",90)
                if expiry and (timezone.now()-profile.password_changed).days >= expiry:
                    return redirect("/account/password/")
                if fleet_mfa_required(request.user) and not profile.otp_secret:
                    return redirect("/account/mfa/")
        response = self.get_response(request)
        response["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'sha256-WqLigmq+8UqU3KoaCe70GpkHzwSEl2FBhhGimsDhxXI='; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; img-src 'self' data:"
        if not path.startswith("/assets/"):
            response["Cache-Control"] = "no-store"
        return response

