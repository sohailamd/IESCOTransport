from .dates import display_date
from .money import money
from .forms import vehicle_option_rows
from .models import status_choices, status_value
import io
import secrets
import re
from datetime import date, timedelta
from urllib.parse import urlencode
import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_otp.oath import TOTP
from .forms import (AssignmentForm, AttachmentForm, DepreciationForm, OfficeForm, ReminderForm,
                    SetupForm, StatusForm, TaxForm, TransferForm, VehicleForm, plate_key)
from .models import (Assignment, Attachment, Audit, DepreciationPolicy, FuelLog, HiddenAuditEntry, LoginAttempt, Office,
                     PasswordHistory, Reminder, SecurityProfile, Setting, STATUSES, StatusEvent,
                     TaxRate, Transfer, Vehicle, VehicleAuction, VehicleInspection)
from .branding import BrandingForm, branding
from .forms import FuelLogForm, VehicleInspectionForm
from .forms import VEHICLE_OPTION_FIELDS, add_vehicle_dropdowns, vehicle_option_values
from .security import audit, decrypt, encrypt, fleet_mfa_required, fleet_role, setting, snapshot

def assets(request, name):
    if name not in ("app.css","app.js"):
        raise Http404
    return FileResponse((settings.BASE_DIR/"assets"/name).open("rb"),content_type="text/css" if name.endswith("css") else "text/javascript")

def verify_otp(profile, code, key):
    if not re.fullmatch(r"[0-9]{6}", code):
        return False
    otp = TOTP(bytes.fromhex(key))
    if not otp.verify(int(code), tolerance=1, min_t=profile.otp_step+1):
        return False
    profile.otp_step = otp.t()
    return True

@transaction.atomic
def signin(request):
    if fleet_role(request.user):
        return redirect("dashboard")
    error = ""
    if request.method == "POST":
        username = request.POST.get("username","").strip()[:150]
        now = timezone.now()
        ip = request.META.get("REMOTE_ADDR","")[:64]
        account, _ = LoginAttempt.objects.get_or_create(identity="user:"+username.casefold())
        source, _ = LoginAttempt.objects.get_or_create(identity="ip:"+ip)
        for attempt in (account,source):
            if attempt.locked_until and attempt.locked_until <= now:
                attempt.failures, attempt.locked_until = 0, None
                attempt.save()
        if not (account.locked_until or source.locked_until):
            user = authenticate(request,username=username,password=request.POST.get("password",""))
            if user and fleet_role(user):
                profile, _ = SecurityProfile.objects.get_or_create(user=user)
                otp_required = fleet_mfa_required(user) and bool(profile.otp_secret)
                if not otp_required or verify_otp(profile,request.POST.get("code",""),decrypt(profile.otp_secret)):
                    profile.last_login_ip = ip or None
                    profile.save()
                    from .navigation import safe_page
                    resume_page = safe_page(request, request.session.get("resume_page", ""))
                    if request.session.get("resume_user") not in (None, "", str(user.pk)):
                        resume_page = ""
                    login(request,user)
                    request.session["fleet_signin_role"] = fleet_role(user)
                    request.session["started"] = request.session["activity"] = int(now.timestamp())
                    for attempt in (account,source):
                        attempt.failures = 0
                        attempt.save()
                    audit(request,"Login")
                    from .navigation import safe_page
                    request.session.pop("resume_page", None)
                    request.session.pop("resume_user", None)
                    destination = resume_page or safe_page(request, request.POST.get("next", ""))
                    if destination:
                        request.session["post_auth_page"] = destination
                    return redirect(destination or "dashboard")
            for attempt, threshold in ((account,setting("lockout_attempts",5)),(source,setting("lockout_attempts",5)*3)):
                attempt.failures += 1
                if attempt.failures >= threshold:
                    attempt.locked_until = now + timedelta(minutes=setting("lockout_minutes",15))
                    audit(request,"Lockout",attempt)
                attempt.save()
        audit(request,"Failed login",new={"username":username})
        error = "Sign-in failed. Check your credentials" + (" and authenticator code" if setting("mfa","admin") != "off" else "") + ", or try again later."
    return render(request,"login.html",{"next_page":request.POST.get("next", request.GET.get("next", "")),"error":error,"mfa_enabled":setting("mfa","admin") != "off"})

@require_POST
def signout(request):
    audit(request,"Logout")
    from .navigation import logout_and_remember
    logout_and_remember(request)
    return redirect("signin")

@transaction.atomic
def password(request):
    if request.method == "POST" and request.POST.get("action") == "mfa_policy":
        policy = request.POST.get("mfa")
        if not request.user.is_superuser:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        if policy not in ("off", "admin"):
            messages.error(request, "Choose a valid two-factor authentication setting.")
        elif not request.user.check_password(request.POST.get("current_password", "")):
            messages.error(request, "Enter your current password to change two-factor authentication.")
        else:
            old = {"value": setting("mfa", "admin")}
            obj, _ = Setting.objects.update_or_create(key="mfa", defaults={"value": policy})
            audit(request, "Two-factor authentication policy changed", obj, old=old)
            messages.success(request, "Two-factor authentication " + ("disabled." if policy == "off" else "enabled."))
            if policy != "off":
                return redirect("mfa")
        return redirect("password")
    form = PasswordChangeForm(request.user,request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        PasswordHistory.objects.create(user=request.user,password_hash=request.user.password)
        user = form.save()
        profile, _ = SecurityProfile.objects.get_or_create(user=user)
        profile.password_changed = timezone.now()
        profile.save()
        update_session_auth_hash(request,user)
        audit(request,"Password changed")
        from .navigation import safe_page
        return redirect(safe_page(request, request.session.pop("post_auth_page", "")) or "dashboard")
    return form_page(request,"Change password",form,account_security=request.user.is_superuser,mfa_enabled=setting("mfa","admin") != "off")

@transaction.atomic
def mfa(request):
    profile, _ = SecurityProfile.objects.get_or_create(user=request.user)
    if profile.otp_secret:
        return render(request,"form.html",{"title":"Authenticator","description":"Authenticator verification is enrolled. The active sign-in policy is managed in Settings."})
    key = decrypt(request.session.get("pending_otp", "")) or secrets.token_hex(20)
    request.session["pending_otp"] = encrypt(key)
    error = ""
    if request.method=="POST":
        if verify_otp(profile,request.POST.get("code",""),key):
            profile.otp_secret = encrypt(key)
            profile.save()
            request.session.pop("pending_otp",None)
            audit(request,"Authenticator enrolled")
            from .navigation import safe_page
            return redirect(safe_page(request, request.session.pop("post_auth_page", "")) or "dashboard")
        error = "Enter the current six-digit code from your authenticator."
    import base64
    return render(request,"mfa.html",{"title":"Set up your authenticator","error":error,"key":base64.b32encode(bytes.fromhex(key)).decode()})

def mfa_qr(request):
    import base64
    key = decrypt(request.session.get("pending_otp", ""))
    if not key:
        raise Http404
    issuer = branding(request)["software_name"]
    from urllib.parse import quote
    uri = "otpauth://totp/" + quote(issuer, safe="") + "?" + urlencode({"secret":base64.b32encode(bytes.fromhex(key)).decode(),"issuer":issuer})
    output=io.BytesIO()
    qrcode.make(uri).save(output,format="PNG")
    output.seek(0)
    return FileResponse(output,content_type="image/png")

def fleet():
    return Vehicle.objects.filter(is_deleted=False).select_related("office")

def reminder_rows():
    today = timezone.localdate()
    end = today + timedelta(days=setting("reminder_days",60))
    rows = [{"vehicle":r.vehicle,"title":r.title,"due_date":r.due_date,"priority":r.priority,"id":r.pk}
            for r in Reminder.objects.filter(completed_on=None,vehicle__is_deleted=False,vehicle__auction__isnull=True,due_date__lte=end).select_related("vehicle")]
    rows += [{"vehicle":a.vehicle,"title":a.label,"due_date":a.expiry,"priority":"Document"}
             for a in Attachment.objects.filter(expiry__lte=end,vehicle__is_deleted=False,vehicle__auction__isnull=True).select_related("vehicle")]
    rows += [{"vehicle":v,"title":"Warranty expiry","due_date":v.warranty_end,"priority":"Warranty"}
             for v in fleet().filter(warranty_end__lte=end,auction__isnull=True)]
    for row in rows:
        row["soon"] = row["due_date"] <= today + timedelta(days=7)
    return sorted(rows,key=lambda r:r["due_date"])

def dashboard(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    vehicles = fleet()
    groups = list(vehicles.order_by().values("status").annotate(total=Count("id")).order_by("-total", "status"))
    total = sum(group["total"] for group in groups)
    for group in groups:
        group["percent"] = round(group["total"] * 100 / total)
    counts = {group["status"]: group["total"] for group in groups}
    reminders = reminder_rows()
    registration_counts = {
        row["registration_status"]: row["total"]
        for row in vehicles.order_by().values("registration_status").annotate(total=Count("id"))
    }
    registered_by_city = (
        vehicles.filter(registration_status=Vehicle.RegistrationStatus.REGISTERED)
        .order_by().values("registration_city").annotate(total=Count("id"))
        .order_by("-total", "registration_city")
    )
    fuel = FuelLog.objects.filter(vehicle__is_deleted=False, recorded_on__range=(month_start, today))
    inspections = VehicleInspection.objects.filter(vehicle__is_deleted=False)
    fuel_totals = fuel.aggregate(litres=Sum("litres"), cost=Sum("fuel_cost"), distance=Sum("distance_km"))
    office_totals = (vehicles.order_by().values("office_id", "office__name", "office__code")
                     .annotate(total=Count("id")).order_by("-total", "office__name", "office__code")[:8])
    category_totals = (vehicles.order_by().values("category").annotate(total=Count("id"))
                       .order_by("-total", "category"))
    transmission_totals = (vehicles.order_by().values("transmission").annotate(total=Count("id"))
                           .order_by("-total", "transmission"))
    return render(request, "dashboard.html", {
        "page": "dashboard", "title": "Fleet overview", "today": today,
        "vehicles": vehicles.select_related("office").order_by("-created_at")[:6],
        "total": total, "available": counts.get(status_value("On Road"), 0),
        "off_road": counts.get("Off Road", 0),
        "maintenance": counts.get("Under Maintenance", 0) + counts.get("Under Repair", 0),
        "transit": counts.get(status_value("In Transit"), 0), "offices": Office.objects.filter(is_active=True).count(),
        "groups": groups, "reminders": reminders[:6], "reminder_count": len(reminders),
        "overdue": sum(row["due_date"] < today for row in reminders),
        "registered": registration_counts.get(Vehicle.RegistrationStatus.REGISTERED, 0),
        "unregistered": registration_counts.get(Vehicle.RegistrationStatus.UNREGISTERED, 0),
        "registration_applied": registration_counts.get(Vehicle.RegistrationStatus.APPLIED, 0),
        "registered_by_city": registered_by_city,
        "fuel_totals": fuel_totals,
        "recent_fuel": FuelLog.objects.filter(vehicle__is_deleted=False).select_related("vehicle").order_by("-recorded_on", "-created_at")[:5],
        "recent_inspections": inspections.select_related("vehicle").order_by("-inspected_on", "-created_at")[:5],
        "inspection_count": inspections.filter(inspected_on__range=(month_start, today)).count(),
        "office_totals": office_totals, "category_totals": category_totals,
        "transmission_totals": transmission_totals,
        "recent_status": StatusEvent.objects.filter(vehicle__is_deleted=False).select_related("vehicle").order_by("-created_at")[:6],
    })


def selected_statuses(request):
    valid = dict(status_choices())
    return [status for status in dict.fromkeys(request.GET.getlist("status")) if status in valid]


def filtered(request):
    vehicles = fleet()
    query = request.GET.get("q","").strip()[:120]
    if query:
        match = Q(registration_key__icontains=plate_key(query)) if plate_key(query) else Q(registration_no__icontains=query)
        for name in ("chassis_no","engine_no","asset_code","make","model","office__name","purpose_of_use"):
            match |= Q(**{name+"__icontains":query})
        current = Assignment.objects.filter(end_date__isnull=True).filter(Q(name__icontains=query)|Q(cnic_last4=query.removeprefix("••••")))
        vehicles = vehicles.filter(match|Q(pk__in=current.values("vehicle")))
    if "model" in request.GET:
        vehicles = vehicles.filter(model=request.GET["model"])
    registration_status = request.GET.get("registration_status", "")
    if registration_status in Vehicle.RegistrationStatus.values:
        vehicles = vehicles.filter(registration_status=registration_status)
    if "registration_city" in request.GET and request.GET["registration_city"] != "__all__":
        vehicles = vehicles.filter(registration_city=request.GET["registration_city"])
    for field in ("category", "transmission", "purpose_of_use"):
        if field in request.GET and request.GET[field] != "__all__":
            vehicles = vehicles.filter(**{field: request.GET[field]})
    statuses = selected_statuses(request)
    if statuses:
        vehicles = vehicles.filter(status__in=statuses)
    office = request.GET.get("office","")
    if office:
        from uuid import UUID
        try:
            ids = {UUID(office)}
        except ValueError:
            return vehicles.none()
        links = list(Office.objects.values_list("pk","parent_id"))
        while True:
            extra = {pk for pk,parent in links if parent in ids} - ids
            if not extra:
                break
            ids.update(extra)
        vehicles=vehicles.filter(office_id__in=ids)
    return vehicles.order_by("registration_key")

def vehicle_list(request):
    from django.core.paginator import Paginator
    vehicles = filtered(request).select_related("office")
    sort_fields = {
        "registration": ("Registration", ("registration_key",)),
        "vehicle": ("Vehicle", ("make", "model")),
        "purpose": ("Purpose of use", ("purpose_of_use",)),
        "year": ("Model year", ("model_year",)),
        "office": ("Office", ("office__name",)),
        "status": ("Status", ("status",)),
        "odometer": ("Odometer", ("odometer_km",)),
    }
    from .detail_settings import definitions
    for field in Vehicle._meta.fields:
        if field.name not in {"id", "registration_key", "is_deleted", "custom_details"}:
            sort_fields.setdefault(field.name, (str(field.verbose_name).capitalize(), (field.name,)))
    for key, config in definitions().items():
        if config.get("custom"):
            from django.db.models.fields.json import KeyTextTransform
            from django.db.models.functions import Cast
            from django.db.models import DecimalField
            expression = KeyTextTransform(key, "custom_details")
            if config.get("kind") == "number":
                expression = Cast(expression, DecimalField(max_digits=30, decimal_places=8))
            alias = "sort_" + key
            vehicles = vehicles.annotate(**{alias: expression})
            sort_fields[key] = (config["label"], (alias,))
    sort = request.GET.get("sort", "registration")
    if sort not in sort_fields:
        sort = "registration"
    descending = request.GET.get("direction") == "desc"
    ordering = [("-" if descending else "") + field for field in sort_fields[sort][1]]
    if sort != "registration":
        ordering.append("registration_key")
    vehicles = vehicles.order_by(*ordering)
    searching = bool(request.GET.get("q", "").strip())
    rows = vehicles if searching else Paginator(vehicles, 100).get_page(request.GET.get("page"))
    columns = {"registration_no": "Registration", "vehicle": "Vehicle", "model_year": "Model year",
               "office": "Office", "status": "Status", "odometer_km": "Odometer (km)"}
    for field in Vehicle._meta.fields:
        if field.name not in {"id", "registration_key", "is_deleted", "custom_details"}:
            columns.setdefault(field.name, str(field.verbose_name).capitalize())
    defaults = {"registration_no", "vehicle", "model_year", "office", "status", "odometer_km"}

    if request.method == "POST":
        from .data_tools import export_table
        format = request.POST.get("format")
        requested_columns = set(request.POST.getlist("column"))
        fields = [key for key in columns if key in requested_columns]
        scope = request.POST.get("scope")
        selected = set(request.POST.getlist("vehicle"))
        if format in ("pdf", "xlsx", "csv") and fields and (scope == "matching" or scope == "selected" and selected):
            export_rows = []
            for vehicle in vehicles:
                if scope == "selected" and str(vehicle.pk) not in selected:
                    continue
                values = {"office": vehicle.office.name, "vehicle": f"{vehicle.make} {vehicle.model}".strip()}
                export_rows.append([values[key] if key in values else getattr(vehicle, key) for key in fields])
            if export_rows:
                metadata = [display_date(timezone.localdate())]
                audit(request, "Export vehicle register", new={"format": format, "count": len(export_rows), "columns": fields})
                return export_table(request, format, "vehicle-register", "Vehicle register", metadata,
                                    [columns[key] for key in fields], export_rows, wide_pdf=True)
        messages.error(request, "Select at least one column and one vehicle to download.")

    query = request.GET.copy()
    query.pop("page", None)
    sort_headers = []
    for key, (label, _) in sort_fields.items():
        params = query.copy()
        params["sort"] = key
        params["direction"] = "desc" if key == sort and not descending else "asc"
        sort_headers.append({
            "key": key, "label": label, "url": "?" + params.urlencode(),
            "direction": ("descending" if descending else "ascending") if key == sort else "",
        })

    from .detail_settings import definitions
    from .money import MONEY_FIELDS
    field_config = definitions()
    display_columns = dict(columns)
    for key, config in field_config.items():
        if config.get("custom"):
            display_columns[key] = config["label"]
        elif key in display_columns:
            display_columns[key] = config.get("label", display_columns[key])
    default_display = ["registration_no", "vehicle", "purpose_of_use", "office", "status", "odometer_km"]
    if "save_columns" in request.GET:
        chosen = [key for key in request.GET.getlist("display_column") if key in display_columns]
        if chosen:
            request.session["register_columns"] = chosen
    chosen = [key for key in request.session.get("register_columns", default_display) if key in display_columns]
    if not chosen:
        chosen = default_display
    for vehicle in rows:
        vehicle.register_cells = []
        for key in chosen:
            if key == "vehicle":
                value = f"{vehicle.make} {vehicle.model}"
            elif key.startswith("custom_"):
                value = vehicle.custom_details.get(key, "")
            elif key == "office":
                value = vehicle.office.name
            else:
                value = getattr(vehicle, key, "")
                field = Vehicle._meta.get_field(key)
                if field.choices:
                    value = getattr(vehicle, f"get_{key}_display")()
                if key in MONEY_FIELDS and value is not None:
                    value = "PKR " + money(value)
            from datetime import date
            if isinstance(value, date):
                value = display_date(value)
            vehicle.register_cells.append((key, value))
    aliases = {"registration_no": "registration", "purpose_of_use": "purpose", "odometer_km": "odometer", "model_year": "year"}
    links = {header["key"]: header for header in sort_headers}
    register_headers = [{"label": display_columns[key], "url": links.get(aliases.get(key, key), {}).get("url", "")} for key in chosen]
    return render(request, "vehicles.html", {
        "display_columns": display_columns, "chosen_columns": chosen, "register_headers": register_headers, "page": "vehicles", "title": "Vehicle register", "vehicles": rows, "statuses": status_choices(), "selected_statuses": selected_statuses(request),
        "offices": Office.objects.order_by("name"), "filters": query.urlencode(),
        "searching": searching, "export_columns": columns, "export_defaults": defaults,
        "registration_statuses": Vehicle.RegistrationStatus.choices,
        "purpose_options": vehicle_option_values("purpose_of_use"),
        "registration_cities": vehicle_option_values("registration_city"),
        "vehicle_breakdown_filters": [
            (key, VEHICLE_OPTION_FIELDS[key], vehicle_option_values(key), request.GET.get(key, "__all__"))
            for key in ("category", "transmission")
        ],
        "sort_headers": [header for header in sort_headers if header["key"] != "year"],
        "year_header": next(header for header in sort_headers if header["key"] == "year"), "sort_field": sort, "sort_direction": "desc" if descending else "asc",
    })

@transaction.atomic
def vehicle_bulk_edit(request):
    candidates = filtered(request).select_related("office")
    form = VehicleForm(request.POST if request.method == "POST" else None)
    excluded = {"office", "registration_no", "chassis_no", "engine_no"}
    form.fields = {key: field for key, field in form.fields.items() if key not in excluded}
    enabled = set(request.POST.getlist("apply"))
    errors = []
    if request.method == "POST":
        from django.core.exceptions import ValidationError
        changes = {}
        for key, field in form.fields.items():
            if key in enabled:
                try:
                    changes[key] = field.clean(request.POST.get(key))
                except ValidationError as error:
                    errors.extend(f"{field.label}: {message}" for message in error.messages)
        selected = set(request.POST.getlist("vehicle"))
        scope = request.POST.get("scope")
        targets = [item for item in candidates if scope == "matching"
                   or (scope == "selected" and str(item.pk) in selected)]
        if not targets:
            errors.append("Select at least one vehicle.")
        if not enabled.intersection(form.fields):
            errors.append("Choose at least one field to update.")
        if not errors:
            updated = 0
            for item in targets:
                old = snapshot(item)
                changed = [key for key, value in changes.items() if getattr(item, key) != value]
                if changed:
                    for key in changed:
                        setattr(item, key, changes[key])
                    item.save(update_fields=[*changed, "updated_at"])
                    audit(request, "Bulk edit vehicle", item, old)
                    updated += 1
            messages.success(request, f"Updated {updated} vehicle(s).")
            return redirect(request.get_full_path())

    if request.method == "POST":
        form.initial.update({key: request.POST.get(key, "") for key in form.fields})
        form.is_bound = False
    add_vehicle_dropdowns(form)
    for field in form.fields.values():
        field.required = False
        field.widget.is_required = False
        from django.forms import DateInput
        if isinstance(field.widget, DateInput):
            from .dates import date_format
            field.widget.attrs.update({"data-date-calendar": "", "data-date-format": date_format()[0], "placeholder": date_format()[1]})

    return render(request, "vehicle_bulk_edit.html", {
        "title": "Bulk edit vehicles", "page": "vehicles", "vehicles": candidates,
        "offices": Office.objects.order_by("name"), "statuses": status_choices(), "selected_statuses": selected_statuses(request),
        "purpose_options": vehicle_option_values("purpose_of_use"),
        "fields": [(field, field.name in enabled) for field in form.visible_fields()],
        "errors": errors, "selected": set(request.POST.getlist("vehicle")),
    })


def search(request):
    now = int(timezone.now().timestamp())
    minute, hits = request.session.get("search_window",[0,0])
    if minute != now//60:
        minute,hits = now//60,0
    if hits >= 90:
        return JsonResponse({"results":[]},status=429)
    request.session["search_window"]=[minute,hits+1]
    if len(request.GET.get("q","").strip())<2:
        return JsonResponse({"results":[]})
    photo=Attachment.objects.filter(vehicle=OuterRef("pk"),kind="photo",inspection__isnull=True).order_by("created_at")
    rows = filtered(request).annotate(photo=Subquery(photo.values("pk")[:1]))[:8]
    return JsonResponse({"results":[{"id":v.pk,"registration":v.registration_no,"vehicle":f"{v.make} {v.model}","office":v.office.name,"status":v.status,"purpose":v.purpose_of_use,"model_year":v.model_year,"photo":v.photo} for v in rows]})

def form_page(request,title,form,**context):
    from .forms import add_office_hierarchy
    if form is not None:
        add_office_hierarchy(form)
    from django.forms import DateField, DateTimeField
    for field in form.fields.values() if form is not None else ():
        if isinstance(field, DateField) and not isinstance(field, DateTimeField):
            from .dates import date_format
            field.widget.attrs.update({"data-date-calendar": "", "data-date-format": date_format()[0], "placeholder": date_format()[1]})
    return render(request,"form.html",{"title":title,"form":form,**context})

@transaction.atomic
def vehicle_edit(request,pk=None):
    instance = get_object_or_404(fleet(),pk=pk) if pk else None
    old = snapshot(instance)
    form = VehicleForm(request.POST if request.method=="POST" else None,instance=instance)
    add_vehicle_dropdowns(form)
    if request.method=="POST" and form.is_valid():
        vehicle = form.save()
        if not pk:
            StatusEvent.objects.create(vehicle=vehicle,office_name=vehicle.office.name,status=vehicle.status,changed_on=timezone.localdate(),reason="Vehicle registered")
        audit(request,"Edit vehicle" if pk else "Register vehicle",vehicle,old)
        messages.success(request,"Vehicle saved.")
        url = reverse("vehicle", kwargs={"pk": vehicle.pk})
        if request.GET.get("list_query"):
            url += "?" + urlencode({"list_query": request.GET["list_query"]})
        return redirect(url)
    return form_page(request,"Edit vehicle" if pk else "Register vehicle",form,page="vehicles",cancel="vehicle_list",item=instance,show_model_purpose=True,model_purposes=setting("vehicle_model_purposes", {}),vehicle_list_query=request.GET.get("list_query", ""))

VEHICLE_ACTIONS = (
    ("status", "Change status"),
    ("assignment", "Assign vehicle"),
    ("transfer", "Request transfer"),
    ("file", "Upload attachment"),
    ("reminder", "Add reminder"),
    ("inspection", "Inspections"),
)


def vehicle_status_history(item):
    events = item.statusevent_set.order_by("-changed_on", "-created_at")
    moves = list(item.transfer_set.filter(received_on__isnull=False)
                 .select_related("source", "destination").order_by("received_on"))
    for event in events:
        if not event.office_name and moves:
            next_move = next((move for move in moves if move.received_on > event.created_at), None)
            event.inferred_office = next_move.source.name if next_move else moves[-1].destination.name
    return events


def vehicle(request,pk):
    item=get_object_or_404(fleet(),pk=pk)
    from .detail_settings import definitions
    config = definitions()
    from .depreciation import vehicle_depreciation
    depreciation_result = vehicle_depreciation(item)
    details = []
    for field in Vehicle._meta.fields:
        if field.name in {"id", "registration_key", "is_deleted", "custom_details"} or config.get(field.name, {}).get("hidden"):
            continue
        value = getattr(item, field.name)
        if field.choices:
            value = getattr(item, f"get_{field.name}_display")()
        if field.name == "odometer_km":
            value = f"{value} km"
        elif field.name in {"purchase_price", "opening_book_value", "salvage_value"} and value is not None:
            value = f"PKR {money(value)}"
        from datetime import date
        if isinstance(value, date):
            value = display_date(value)
        details.append((field.name, config.get(field.name, {}).get("label", str(field.verbose_name).capitalize()), None if value == "" else value))
    for key, row in config.items():
        if row.get("custom") and not row.get("hidden"):
            details.append((key, row["label"], item.custom_details.get(key) or None))
    if depreciation_result.get("ready"):
        effective = {"depreciation_start_date": depreciation_result["start"],
                     "salvage_value": "PKR " + depreciation_result["salvage"],
                     "useful_life_months": depreciation_result.get("life"),
                     "depreciation_method": depreciation_result["method"]}
        def use_policy_value(key, value):
            return key in effective and (value is None or (
                depreciation_result.get("scope") == "All vehicles" and key != "depreciation_start_date"))
        details = [(key, label + (" (applied policy)" if use_policy_value(key, value) else ""),
                    effective[key] if use_policy_value(key, value) else value) for key, label, value in details]
        details.extend([
            ("calculated_book_value", "Current book value", "PKR " + depreciation_result["book"]),
            ("calculated_depreciation", "Accumulated depreciation", "PKR " + depreciation_result["depreciation"]),
            ("valuation_date", "Valuation date", depreciation_result["as_of"]),
        ])
        if depreciation_result.get("monthly"):
            details.append(("monthly_depreciation", "Monthly depreciation", "PKR " + depreciation_result["monthly"]))
    photos = item.attachment_set.filter(kind="photo", inspection__isnull=True)
    files = item.attachment_set.exclude(kind="photo")
    events = vehicle_status_history(item)
    assignments = item.assignment_set.select_related("office").order_by("-start_date")
    transfers = item.transfer_set.select_related("source", "destination").order_by("-created_at")
    reminders = item.reminder_set.order_by("due_date")
    report_sections = {
        "photos": "Vehicle photos", "files": "Documents", "events": "Status history",
        "assignments": "Assignment history", "transfers": "Transfer history", "reminders": "Reminders",
    }
    preference_key = f"vehicle_pdf:{request.user.pk}"
    valid_fields = {key for key, _, _ in details}
    preferences = setting(preference_key, None)
    if request.method == "POST" and request.POST.get("action") == "save_vehicle_pdf":
        fields = valid_fields.intersection(request.POST.getlist("field"))
        sections = report_sections.keys() & set(request.POST.getlist("section"))
        if fields or sections:
            Setting.objects.update_or_create(key=preference_key, defaults={
                "value": {"fields": sorted(fields), "sections": sorted(sections)},
            })
            messages.success(request, "PDF settings saved for all vehicle reports.")
        else:
            messages.error(request, "Choose at least one field or section to save.")
        return redirect("vehicle", pk=pk)
    if request.method == "POST" and request.POST.get("action") == "vehicle_pdf":
        from .vehicle_pdf import display, vehicle_pdf

        fields = set(request.POST.getlist("field"))
        selected = set(request.POST.getlist("section"))
        report_details = [(label, value) for key, label, value in details if key in fields]
        if report_details or selected.intersection(report_sections):
            sections = []
            if "files" in selected:
                sections.append(("Documents", [
                    f"{row.label} · {row.get_kind_display()} · Expiry {display(row.expiry)}" for row in files
                ]))
            if "events" in selected:
                sections.append(("Status history", [
                    f"{display(row.changed_on)} · {row.status} · Office: "
                    f"{row.office_name or getattr(row, 'inferred_office', 'Not recorded')} · {row.reason}"
                    + (f" · Ref {row.reference_no}" if row.reference_no else "")
                    + (f" · {row.remarks}" if row.remarks else "") for row in events
                ]))
            if "assignments" in selected:
                sections.append(("Assignment history", [
                    f"{row.name} · {row.designation or 'No designation'} · {row.office.name} · "
                    f"{display(row.start_date)} to {display(row.end_date) if row.end_date else 'Active'} · "
                    f"{row.handover_odometer} km"
                    + (f" · Employee ID {row.employee_id}" if row.employee_id else "")
                    + (f" · CNIC ending {row.cnic_last4}" if row.cnic_last4 else "")
                    + (f" · {row.note}" if row.note else "") for row in assignments
                ]))
            if "transfers" in selected:
                sections.append(("Transfer history", [
                    f"{row.source.name} → {row.destination.name} · {row.get_status_display()} · {row.reason} · "
                    f"Requested {display(row.created_at)} · Dispatched {display(row.dispatched_on)} · "
                    f"Received {display(row.received_on)}"
                    + (f" · Order {row.order_no}" if row.order_no else "")
                    + (f" · Gate pass {row.gate_pass_no}" if row.gate_pass_no else "") for row in transfers
                ]))
            if "reminders" in selected:
                sections.append(("Reminders", [
                    f"{row.title} · {row.priority} · Due {display(row.due_date)}"
                    + (f" · Completed {display(row.completed_on)}" if row.completed_on else "")
                    + (f" · {row.completion_note}" if row.completion_note else "") for row in reminders
                ]))
            audit(request, "Export vehicle PDF", item, new={"fields": sorted(fields), "sections": sorted(selected)})
            return vehicle_pdf(request, item, report_details, sections, photos if "photos" in selected else ())
        messages.error(request, "Choose at least one field or section to download.")
    # Extend the dial in 100,000 km steps. The scale is not a mileage limit.
    auction = VehicleAuction.objects.filter(vehicle=item).first()
    gauge_max = (item.odometer_km // 100_000 + 1) * 100_000
    gauge_fraction = item.odometer_km / gauge_max
    gauge_fields = {"fuel_type", "tank_capacity_litres", "transmission"}
    heading_fields = {"registration_no", "status", "make", "model", "office"}
    detail_groups = [
        ("Vehicle overview", ["registration_no", "status", "office", "make", "model", "model_year", "category", "purpose_of_use", "odometer_km"]),
        ("Identification & registration", ["registration_status", "chassis_no", "engine_no", "asset_code", "registration_city", "registration_province", "registration_book_no", "owner_name", "barcode_value"]),
        ("Technical specifications", ["variant", "colour", "engine_cc", "fuel_type", "transmission", "tank_capacity_litres", "seats", "tyre_size", "rim_size"]),
        ("Purchase & valuation", ["purchase_date", "purchase_price", "calculated_book_value", "calculated_depreciation", "monthly_depreciation", "valuation_date", "opening_book_value", "depreciation_start_date", "depreciation_method", "useful_life_months", "salvage_value"]),
        ("Procurement & warranty", ["supplier", "tender_ref", "invoice_no", "funding_source", "warranty_start", "warranty_end"]),
        ("Record information", ["remarks", "created_at", "updated_at"]),
    ]
    details_by_key = {key: (label, value) for key, label, value in details}
    used = set()
    grouped_details = []
    for group_title, keys in detail_groups:
        entries = [details_by_key[key] for key in keys if key in details_by_key]
        used.update(keys)
        if entries:
            grouped_details.append((group_title, entries))
    extra_details = [(label, value) for key, label, value in details if key not in used]
    if extra_details:
        grouped_details.insert(-1, ("Additional details", extra_details))
    return render(request, "vehicle.html", {
        "grouped_vehicle_details": grouped_details, "vehicle_details": [(label, value) for key, label, value in details],
        "depreciation_result": depreciation_result, "auction": auction, "can_record_auction": item.status == status_value("Off Road"),
        "auction_contact": decrypt(auction.contact_detail) if auction and request.fleet_can_edit else "",
        "gauge_specs": [(label, value) for key, label, value in details if key in gauge_fields],
        "gauge_max": gauge_max, "gauge_progress": round(gauge_fraction * 100, 3),
        "gauge_angle": round(180 * gauge_fraction - 90, 3),
        "gauge_ticks": range(-90, 91, 15),
        "report_fields": [(key, label) for key, label, _ in details],
        "report_sections": report_sections, "vehicle_actions": VEHICLE_ACTIONS,
        "pdf_fields": preferences["fields"] if preferences is not None else valid_fields,
        "pdf_sections": preferences["sections"] if preferences is not None else report_sections,
        "page": "vehicles", "title": item.registration_no, "item": item, "photos": photos,
        "files": files, "events": events, "assignments": assignments, "transfers": transfers, "reminders": reminders,
    })


@require_POST
@transaction.atomic
def archive(request,pk):
    item = get_object_or_404(fleet(),pk=pk)
    if VehicleAuction.objects.filter(vehicle=item).exists():
        messages.error(request,"This vehicle is retained in the auction register.")
        return redirect("vehicle",pk=pk)
    if item.transfer_set.filter(status__in=["requested","in_transit"]).exists():
        messages.error(request,"Close the open transfer before archiving.")
        return redirect("vehicle",pk=pk)
    old = snapshot(item)
    item.is_deleted=True
    item.save()
    audit(request,"Archive vehicle",item,old)
    return redirect("vehicle_list")

def shift_later_fuel_totals(item, entry, difference):
    from django.db.models import F

    # Entries capture odometer totals in save order, regardless of trip date.
    item.fuellog_set.filter(created_at__gt=entry.created_at, distance_km__isnull=False).update(
        odometer_km=F("odometer_km") + difference, updated_at=timezone.now(),
    )


def vehicle_log(request, item, action):
    inspection = action == "inspection"
    form_class = VehicleInspectionForm if inspection else FuelLogForm
    title = "Inspections" if inspection else "Fuel and kilometres"
    editing = None
    if request.fleet_can_edit and not inspection and request.GET.get("edit"):
        from uuid import UUID
        try:
            entry_id = UUID(request.GET["edit"])
        except ValueError as error:
            raise Http404 from error
        editing = get_object_or_404(item.fuellog_set, pk=entry_id)
        title = "Edit fuel and kilometre entry"
        if request.method == "POST" and request.POST.get("action") == "delete_fuel":
            distance = editing.distance_km or 0
            if not item.fuellog_set.exclude(pk=editing.pk).exists():
                distance = item.odometer_km
            elif editing.distance_km is None:
                latest_reading = item.fuellog_set.filter(distance_km__isnull=True).order_by("-created_at", "-pk").first()
                if latest_reading.pk == editing.pk:
                    previous = item.fuellog_set.filter(distance_km__isnull=True).exclude(pk=editing.pk).order_by("-created_at", "-pk").first()
                    previous_reading = previous.odometer_km if previous else 0
                    distance = min(item.odometer_km, max(0, editing.odometer_km - previous_reading))
            if distance > item.odometer_km:
                messages.error(request, "This entry cannot be deleted because the resulting odometer would be below zero.")
                return redirect(request.get_full_path())
            if distance:
                shift_later_fuel_totals(item, editing, -distance)
                old_vehicle = snapshot(item)
                item.odometer_km -= distance
                item.save(update_fields=["odometer_km", "updated_at"])
                audit(request, "Update vehicle odometer", item, old_vehicle)
            audit(request, "Delete fuel and kilometre entry", editing, snapshot(editing), new={})
            editing.delete()
            messages.success(request, f"Entry deleted. Total kilometres: {item.odometer_km} km.")
            return redirect("vehicle_action", pk=item.pk, action=action)

    date_field = "inspected_on" if inspection else "recorded_on"
    initial = {} if editing else {date_field: timezone.localdate()}
    if inspection:
        initial["odometer_km"] = item.odometer_km
    form = form_class(request.POST if request.method == "POST" else None,
                      request.FILES if request.method == "POST" else None,
                      initial=initial, instance=editing)
    old_record = snapshot(editing) if editing else None
    legacy_entry = editing is not None and editing.distance_km is None
    if legacy_entry:
        form.fields.pop("distance_km")
    difference = 0
    if request.method == "POST" and inspection and form.is_valid():
        if form.cleaned_data["odometer_km"] < item.odometer_km:
            form.add_error("odometer_km", f"Enter the latest total reading, at least {item.odometer_km:,} km.")
    if request.method == "POST" and form.is_valid() and not inspection and not legacy_entry:
        old_distance = old_record["distance_km"] if editing else 0
        difference = form.cleaned_data["distance_km"] - old_distance
        total = item.odometer_km + difference
        if not 0 <= total <= 2_147_483_647:
            form.add_error("distance_km", "The resulting odometer reading is outside the supported range.")

    if request.method == "POST" and not form.errors:
        record = form.save(commit=False)
        record.vehicle = item
        if not inspection and not legacy_entry:
            record.odometer_km = old_record["odometer_km"] + difference if editing else total
        record.save()
        if editing and difference:
            shift_later_fuel_totals(item, record, difference)
        for index, photo in enumerate(form.cleaned_data.get("photos", ()), start=1):
            Attachment.objects.create(vehicle=item, inspection=record, kind="photo",
                                      label=f"Inspection photo {index}", file=photo)
        updated_odometer = (
            max(item.odometer_km, record.odometer_km or 0) if inspection else item.odometer_km + difference
        )
        if updated_odometer != item.odometer_km:
            old = snapshot(item)
            item.odometer_km = updated_odometer
            item.save(update_fields=["odometer_km", "updated_at"])
            audit(request, "Update vehicle odometer", item, old)
        if editing:
            audit(request, "Edit fuel and kilometre entry", record, old_record)
        else:
            audit(request, "Record inspection" if inspection else "Record fuel and kilometres", record)
        messages.success(request, "Inspection saved." if inspection else "Fuel and kilometre entry saved.")
        return redirect("vehicle_action", pk=item.pk, action=action)

    records = (item.vehicleinspection_set.prefetch_related("photos").order_by("-inspected_on", "-created_at")
               if inspection else item.fuellog_set.order_by("-recorded_on", "-created_at"))
    return form_page(request, title, form if request.fleet_can_edit else None, page="vehicles",
                     description=item.registration_no, item=item, vehicle_actions=VEHICLE_ACTIONS,
                     active_vehicle_action=action, vehicle_history_template="vehicle_log_history.html", log_records=records,
                     editing_fuel=editing, legacy_fuel=legacy_entry)


def export_vehicle_action(request, item, action, output):
    from .data_tools import cell, export_table

    if action == "status":
        title = "Status history"
        headers = ["Date", "Status", "Office", "Reason", "Reference no", "Remarks"]
        rows = [[row.changed_on, row.status, row.office_name or getattr(row, "inferred_office", "Not recorded"),
                 row.reason, row.reference_no, row.remarks] for row in vehicle_status_history(item)]
    elif action == "assignment":
        title = "Assignment history"
        headers = ["Name", "Designation", "Employee ID", "Office", "Start date", "End date",
                   "Handover odometer (km)", "Notes"]
        rows = [[row.name, row.designation, row.employee_id, row.office.name, row.start_date,
                 row.end_date or "Active", row.handover_odometer, row.note]
                for row in item.assignment_set.select_related("office").order_by("-start_date", "-created_at")]
    elif action == "transfer":
        title = "Transfer history"
        headers = ["From office", "To office", "Status", "Requested", "Dispatched", "Received",
                   "Reason", "Order no", "Gate pass no"]
        rows = [[row.source.name, row.destination.name, row.get_status_display(), row.created_at,
                 row.dispatched_on, row.received_on, row.reason, row.order_no, row.gate_pass_no]
                for row in item.transfer_set.select_related("source", "destination").order_by("-created_at")]
    elif action == "file":
        title = "Attachments"
        headers = ["Label", "Type", "Uploaded", "Expiry date"]
        rows = [[row.label, row.get_kind_display(), row.created_at, row.expiry]
                for row in item.attachment_set.filter(inspection__isnull=True).order_by("-created_at")]
    elif action == "reminder":
        title = "Vehicle reminders"
        headers = ["Title", "Due date", "Priority", "Status", "Completed", "Completion note"]
        rows = [[row.title, row.due_date, row.priority, "Completed" if row.completed_on else "Open",
                 row.completed_on, row.completion_note]
                for row in item.reminder_set.order_by("due_date", "created_at")]
    elif action == "fuel":
        title = "Fuel and kilometre history"
        headers = ["Date", "Kilometres added", "Total kilometres", "Fuel (litres)", "Fuel cost (PKR)", "Notes"]
        rows = [[row.recorded_on, row.distance_km, row.odometer_km, row.litres, row.fuel_cost, row.notes]
                for row in item.fuellog_set.order_by("-recorded_on", "-created_at")]
    elif action == "inspection":
        title = "Inspection history"
        headers = ["Date", "Inspector", "Location", "Odometer (km)", "Outcome", "Notes", "Photos"]
        rows = [[row.inspected_on, row.inspector, row.location, row.odometer_km, row.get_outcome_display(),
                 row.notes, row.photo_count]
                for row in item.vehicleinspection_set.annotate(photo_count=Count("photos"))
                .order_by("-inspected_on", "-created_at")]
    else:
        raise Http404

    title = f"{item.registration_no} · {title}"
    metadata = [display_date(timezone.localdate()), f"{len(rows)} records"]
    vehicle_summary = [
        ("Registration no", item.registration_no),
        ("Vehicle", f"{item.make} {item.model}".strip() or "—"),
        ("Model year", item.model_year if item.model_year is not None else "—"),
        ("Category", item.category or "—"),
        ("Current office", f"{item.office.name} ({item.office.code})"),
        ("Current status", item.status),
        ("Odometer", f"{item.odometer_km:,} km"),
        ("Asset code", item.asset_code or "—"),
    ]
    audit(request, "Print vehicle history" if output == "print" else "Export vehicle history PDF",
          item, new={"history": action, "count": len(rows)})
    if output == "print":
        return render(request, "office_print.html", {
            "title": title, "metadata": metadata, "headers": headers, "rows": [[cell(value) if isinstance(value, date) else value for value in row] for row in rows],
            "vehicle_summary": vehicle_summary,
            "back_url": reverse("vehicle_action", kwargs={"pk": item.pk, "action": action}),
        })
    return export_table(request, "pdf", f"{item.registration_no}-{action}", title, metadata,
                        headers, rows or [["No records"] + [""] * (len(headers) - 1)],
                        wide_pdf=True, vehicle_summary=vehicle_summary)


@transaction.atomic
def vehicle_action(request,pk,action):
    item = get_object_or_404(fleet().select_related("office"), pk=pk)
    if action == "fuel":
        return redirect("vehicle_action", pk=pk, action="inspection")
    if request.method == "POST" and action in ("status","assignment","transfer","inspection") and VehicleAuction.objects.filter(vehicle=item).exists():
        messages.error(request,"This vehicle has been auctioned.")
        return redirect("vehicle",pk=pk)
    output = request.GET.get("format")
    if request.method == "GET" and output in ("print", "pdf"):
        return export_vehicle_action(request, item, action, output)
    if action in ("fuel", "inspection"):
        return vehicle_log(request, item, action)
    kinds={"status":(StatusForm,"Change status"),"assignment":(AssignmentForm,"Record assignment"),"transfer":(TransferForm,"Request transfer"),"file":(AttachmentForm,"Upload photo or document"),"reminder":(ReminderForm,"Add reminder")}
    if action not in kinds:
        raise Http404
    form_class,title=kinds[action]
    options={}
    if action=="transfer":
        options["source"]=item.office_id
    initial={"start_date":timezone.localdate(),"changed_on":timezone.localdate(),"handover_odometer":item.odometer_km}
    form=form_class(request.POST if request.method=="POST" else None,request.FILES,initial=initial,**options)
    if request.method=="POST" and form.is_valid():
        record=form.save(commit=False)
        previous=snapshot(item)
        if action in ("status","assignment") and item.status==status_value("In Transit"):
            form.add_error(None,"Receive or cancel the transfer first.")
        if action=="assignment":
            current=item.assignment_set.filter(end_date=None).first()
            if not item.office.is_active:
                form.add_error(None,"The vehicle’s office is inactive.")
            if current and record.start_date < current.start_date:
                form.add_error("start_date","The date precedes the active assignment.")
        if action=="transfer" and item.transfer_set.filter(status__in=["requested","in_transit"]).exists():
            form.add_error(None,"This vehicle already has an open transfer.")
        if not form.errors:
            record.vehicle=item
            if action=="status":
                record.office_name = item.office.name
                item.status=record.status
                item.save()
            if action=="transfer":
                record.source=item.office
            if action=="assignment":
                if current:
                    old=snapshot(current)
                    current.end_date=record.start_date
                    current.save()
                    audit(request,"End assignment",current,old)
                record.office=item.office
                record.cnic_last4=record.cnic[-4:]
                record.cnic=encrypt(record.cnic)
                record.phone=encrypt(record.phone)
                item.odometer_km=max(item.odometer_km,record.handover_odometer)
                item.save()
            record.save()
            audit(request,title,record)
            if snapshot(item) != previous:
                audit(request,"Update vehicle",item,previous)
            messages.success(request,"Record saved.")
            return redirect("vehicle",pk=pk)
    history = {}
    if action == "status":
        history["events"] = vehicle_status_history(item)
    elif action == "assignment":
        history["assignments"] = item.assignment_set.select_related("office").order_by("-start_date", "-created_at")
    elif action == "transfer":
        history["transfers"] = item.transfer_set.select_related("source", "destination").order_by("-created_at")
    if history:
        history["vehicle_history_template"] = f"vehicle_history_{action}.html"
    return form_page(request, title, form, page="vehicles", description=item.registration_no,
                     item=item, vehicle_actions=VEHICLE_ACTIONS, active_vehicle_action=action, **history)

@require_POST
@transaction.atomic
def transfer_step(request,pk,step):
    move=get_object_or_404(Transfer.objects.select_related("vehicle","destination"),pk=pk,vehicle__is_deleted=False)
    item=move.vehicle
    allowed={"requested":("dispatch","cancel"),"in_transit":("receive","cancel")}
    if step not in allowed.get(move.status,()):
        return HttpResponse("Invalid transfer transition.",status=409)
    if step in ("dispatch","receive") and not move.destination.is_active:
        messages.error(request,"The destination office is inactive.")
        return redirect("vehicle",pk=item.pk)
    old=snapshot(move)
    old_item=snapshot(item)
    if step=="dispatch":
        move.prior_status=item.status
        item.status=status_value("In Transit")
        move.status="in_transit"
        move.dispatched_on=timezone.now()
    elif step=="receive":
        move.status="received"
        move.received_on=timezone.now()
        item.office=move.destination
        item.status=move.prior_status
        for assignment in item.assignment_set.filter(end_date=None):
            prior=snapshot(assignment)
            assignment.end_date=max(assignment.start_date,timezone.localdate())
            assignment.save()
            audit(request,"End assignment",assignment,prior)
    else:
        if move.status=="in_transit":
            item.status=move.prior_status
        move.status="cancelled"
    move.save()
    item.save()
    if old_item["status"]!=item.status:
        StatusEvent.objects.create(vehicle=item,office_name=item.office.name,status=item.status,changed_on=timezone.localdate(),reason=f"Transfer {step}",reference_no=move.order_no)
    audit(request,f"Transfer {step}",move,old)
    audit(request,"Update vehicle",item,old_item)
    messages.success(request,f"Transfer {move.get_status_display().lower()}.")
    return redirect("vehicle",pk=item.pk)

def attachment(request,pk):
    obj=get_object_or_404(Attachment,pk=pk,vehicle__is_deleted=False)
    try:
        handle=obj.file.open("rb")
    except FileNotFoundError:
        raise Http404
    photo=obj.kind=="photo"
    return FileResponse(handle,as_attachment=not photo,filename="photo.jpg" if photo else "document.pdf",content_type="image/jpeg" if photo else "application/pdf")

def offices(request):
    rows=list(Office.objects.order_by("name", "code"))
    child={}
    for office in rows:
        child.setdefault(office.parent_id,[]).append(office)
    tree=[]
    query=request.GET.get("q","").casefold().strip()
    pending=[(x,0,[]) for x in reversed(child.get(None,[]))]
    while pending:
        office,depth,parents=pending.pop()
        trail=parents+[office.name]
        if not query or query in (office.code+" "+" ".join(trail)).casefold():
            tree.append({"office":office,"depth":depth,"trail":" › ".join(trail),"has_children":bool(child.get(office.pk))})
        pending.extend((x,depth+1,trail) for x in reversed(child.get(office.pk,[])))
    columns = {"code":"Code", "trail":"Office hierarchy", "type":"Type", "status":"Status"}
    if request.method == "POST":
        from .data_tools import export_table
        selected = set(request.POST.getlist("office"))
        fields = [key for key in columns if key in request.POST.getlist("column")]
        rows = []
        for row in tree:
            office = row["office"]
            if str(office.pk) in selected:
                values = {"code":office.code, "trail":row["trail"], "type":office.office_type,
                          "status":"Active" if office.is_active else "Inactive"}
                rows.append([values[key] for key in fields])
        fmt = request.POST.get("format")
        if fields and rows and fmt in ("csv", "xlsx", "pdf", "print"):
            headers = [columns[key] for key in fields]
            metadata = [display_date(timezone.localdate())]
            if fmt == "print":
                return render(request,"office_print.html",{"title":"Office list","headers":headers,"rows":rows,"metadata":metadata})
            audit(request,"Export office list",new={"format":fmt,"count":len(rows),"columns":fields})
            return export_table(request,fmt,"office-list","Office list",metadata,headers,rows)
        messages.error(request,"Select at least one office and one column.")
    return render(request,"offices.html",{"title":"Offices","page":"offices","rows":tree,"columns":columns})

@transaction.atomic
def office_edit(request,pk=None):
    instance=get_object_or_404(Office,pk=pk) if pk else None
    old=snapshot(instance)
    if instance and request.method == "POST" and request.POST.get("action") == "delete_office":
        try:
            with transaction.atomic():
                audit(request,"Delete office",instance,old=old,new={"name":instance.name,"code":instance.code})
                instance.delete()
        except ProtectedError:
            messages.error(request,"This office has linked records and cannot be deleted. You can deactivate it by clearing Is active and saving.")
            return redirect("office_edit",pk=pk)
        messages.success(request,"Office deleted.")
        return redirect("offices")
    form=OfficeForm(request.POST if request.method=="POST" else None,instance=instance,initial={"phone":decrypt(instance.phone) if instance else ""})
    if request.method=="POST" and form.is_valid():
        obj=form.save(commit=False)
        obj.phone=encrypt(obj.phone)
        obj.save()
        audit(request,"Edit office" if pk else "Create office",obj,old)
        return redirect("offices")
    return form_page(request,"Edit office" if pk else "Add office",form,page="offices",cancel="offices",delete_office=instance)

def transfers(request):
    rows=Transfer.objects.select_related("vehicle","source","destination").order_by("vehicle__registration_key", "-created_at")
    return render(request,"transfers.html",{"title":"Transfers","page":"transfers","rows":rows[:250]})

def reminders(request):
    completed=Reminder.objects.filter(completed_on__isnull=False,vehicle__is_deleted=False,vehicle__auction__isnull=True).select_related("vehicle").order_by("-completed_on")[:100]
    query = request.GET.get("q", "").strip()[:120]
    matches = filtered(request).filter(auction__isnull=True).select_related("office").order_by("registration_key") if query and request.fleet_can_edit else Vehicle.objects.none()
    return render(request,"reminders.html",{"title":"Reminders","page":"reminders","today":timezone.localdate(),"reminders":reminder_rows(),"completed":completed,"vehicle_query":query,"vehicle_matches":matches[:20],"vehicle_match_count":matches.count()})

@require_POST
@transaction.atomic
def complete(request,pk):
    row=get_object_or_404(Reminder,pk=pk,vehicle__is_deleted=False,completed_on=None)
    old=snapshot(row)
    row.completed_on=timezone.localdate()
    row.completion_note=request.POST.get("note","")[:2000]
    row.save()
    audit(request,"Complete reminder",row,old)
    return redirect("reminders")

@transaction.atomic
def setup(request, section="general"):
    section_titles = {"general": "General settings", "appearance": "Appearance", "branding": "Software branding", "office-types": "Office types", "model-purposes": "Purpose by model", "depreciation": "Depreciation policies", "tax-rates": "Token tax rates"}
    if section not in section_titles:
        raise Http404

    from .models import office_type_choices
    if request.method == "POST" and request.POST.get("action") == "office_type":
        from django import forms
        from django.core.exceptions import ValidationError
        values = [value for value, _ in office_type_choices()]
        original = request.POST.get("original", "")
        try:
            value = forms.CharField(max_length=30).clean(request.POST.get("value"))
            operation = request.POST.get("operation", "add")
            if operation not in ("add", "edit", "delete"):
                raise ValidationError("Choose a valid operation.")
            if operation == "delete":
                if value not in values:
                    raise ValidationError("That office type no longer exists.")
                if len(values) == 1:
                    raise ValidationError("Keep at least one office type.")
                values.remove(value)
            else:
                if any(item.casefold() == value.casefold() and item != original for item in values):
                    raise ValidationError("That office type already exists.")
                if operation == "edit":
                    if original not in values:
                        raise ValidationError("That office type no longer exists.")
                    values[values.index(original)] = value
                    Office.objects.filter(office_type=original).update(office_type=value, updated_at=timezone.now())
                else:
                    values.append(value)
            obj, _ = Setting.objects.update_or_create(key="office_types", defaults={"value": values})
            audit(request, "Manage office types", obj, old={"value": original}, new={"operation": operation, "value": value})
            messages.success(request, "Office types updated. Existing office records are preserved when a choice is deleted.")
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return redirect("setup_section", section="office-types")

    if request.method == "POST" and request.POST.get("action") == "model_purpose":
        model = request.POST.get("model", "")
        purpose = request.POST.get("purpose", "")
        if model not in vehicle_option_values("model") or (purpose and purpose not in vehicle_option_values("purpose_of_use")):
            messages.error(request, "Choose a listed model and purpose.")
        else:
            mapping = setting("vehicle_model_purposes", {})
            key = model.casefold()
            old = mapping.get(key, "")
            mapping[key] = purpose
            record, _ = Setting.objects.update_or_create(key="vehicle_model_purposes", defaults={"value": mapping})
            count = Vehicle.objects.filter(model__iexact=model).exclude(purpose_of_use=purpose).update(
                purpose_of_use=purpose, updated_at=timezone.now()
            )
            audit(request, "Set model purpose", record, old={"model": model, "purpose": old},
                  new={"model": model, "purpose": purpose, "vehicles_updated": count})
            messages.success(request, f"Model purpose saved. Updated {count} vehicle(s).")
        return redirect("setup_section", section="model-purposes")
    if request.method == "POST" and request.POST.get("action") == "delete_vehicle_option":
        field = request.POST.get("option_field")
        value = request.POST.get("option_value", "")
        if field in VEHICLE_OPTION_FIELDS:
            values = vehicle_option_values(field)
            value = next((entry for entry in values if str(entry) == value), None)
            if value is not None:
                key = f"vehicle_options_hidden:{field}"
                hidden = setting(key, [])
                obj, _ = Setting.objects.update_or_create(key=key, defaults={"value": [*hidden, value]})
                audit(request, "Delete vehicle dropdown option", obj, new={"field": field, "value": value})
                messages.success(request, f"Deleted {value} from dropdown choices. Existing records are preserved.")
            else:
                messages.error(request, "That option no longer exists.")
        else:
            messages.error(request, "Choose a vehicle field.")
        return redirect("vehicle_dropdown_settings")
    if request.method == "POST" and request.POST.get("action") == "vehicle_option":
        from django.core.exceptions import ValidationError
        field = request.POST.get("option_field")
        values = []
        level = "error"
        message = "Choose a vehicle field."
        if field in VEHICLE_OPTION_FIELDS:
            try:
                option_field = Vehicle._meta.get_field(field).formfield()
                if field == "status":
                    from django import forms
                    option_field = forms.CharField(max_length=32)
                value = option_field.clean(request.POST.get("option_value"))
                if value in (None, ""):
                    raise ValidationError("Enter a value.")
                hidden_key = f"vehicle_options_hidden:{field}"
                hidden = setting(hidden_key, [])
                if value in hidden:
                    Setting.objects.update_or_create(key=hidden_key, defaults={"value": [entry for entry in hidden if entry != value]})
                values = vehicle_option_values(field)
                original = request.POST.get("option_original", "")
                if original:
                    original = option_field.clean(original)
                    if original not in values:
                        raise ValidationError("That option no longer exists.")
                    if any(entry != original and str(entry).casefold() == str(value).casefold() for entry in values):
                        raise ValidationError("That value already exists. Choose a different name.")
                    key = f"vehicle_options:{field}"
                    options = [entry for entry in setting(key, []) if entry != original]
                    obj, _ = Setting.objects.update_or_create(key=key, defaults={"value": [*options, value]})
                    if field == "status":
                        mapping = setting("vehicle_status_names", {})
                        from .models import STATUSES
                        for name, _ in STATUSES:
                            if mapping.get(name, name) == original:
                                mapping[name] = value
                        Setting.objects.update_or_create(key="vehicle_status_names", defaults={"value": mapping})
                        StatusEvent.objects.filter(status=original).update(status=value)
                        Transfer.objects.filter(prior_status=original).update(prior_status=value)
                    if field in ("model", "purpose_of_use"):
                        mapping = setting("vehicle_model_purposes", {})
                        if field == "model" and original.casefold() in mapping:
                            mapping[value.casefold()] = mapping.pop(original.casefold())
                        if field == "purpose_of_use":
                            mapping = {key: value if purpose == original else purpose for key, purpose in mapping.items()}
                        Setting.objects.update_or_create(key="vehicle_model_purposes", defaults={"value": mapping})
                    count = Vehicle.objects.filter(**{field: original}).update(**{field: value, "updated_at": timezone.now()})
                    audit(request, "Edit vehicle dropdown option", obj, old={"field": field, "value": original},
                          new={"field": field, "value": value, "vehicles_updated": count})
                    values = vehicle_option_values(field)
                    level, message = "success", f"Saved {value}. Updated {count} vehicle(s)."
                elif any(str(value).casefold() == str(entry).casefold() for entry in values):
                    level, message = "info", "That option is already available."
                else:
                    key = f"vehicle_options:{field}"
                    options = setting(key, [])
                    obj, _ = Setting.objects.update_or_create(key=key, defaults={"value": [*options, value]})
                    audit(request, "Add vehicle dropdown option", obj, new={"field": field, "value": value})
                    values = vehicle_option_values(field)
                    level, message = "success", f"Saved {value} to {VEHICLE_OPTION_FIELDS[field]}."
            except ValidationError as error:
                message = " ".join(error.messages)
        if request.headers.get("Accept") == "application/json":
            return JsonResponse({"level": level, "message": message, "values": values, "counts": dict(vehicle_option_rows(field)) if field in VEHICLE_OPTION_FIELDS else {}},
                                status=400 if level == "error" else 200)
        getattr(messages, level)(request, message)
        return redirect("vehicle_dropdown_settings")
    brand = branding(request)
    brand_post = request.method == "POST" and request.POST.get("action") == "branding"
    brand_form = BrandingForm(request.POST if brand_post else None, request.FILES if brand_post else None, initial=brand)
    if brand_post and brand_form.is_valid():
        cleaned = brand_form.cleaned_data
        Setting.objects.update_or_create(key="software_name", defaults={"value": cleaned["software_name"]})
        if cleaned["logo"] or cleaned["remove_logo"]:
            Setting.objects.update_or_create(key="software_logo", defaults={"value": cleaned["logo"] or ""})
        audit(request, "Branding updated", new={"software_name": cleaned["software_name"], "logo_changed": bool(cleaned["logo"] or cleaned["remove_logo"])})
        messages.success(request, "Branding saved.")
        return redirect("setup_section", section="branding")
    initial={key:setting(key,field.initial) for key,field in SetupForm.base_fields.items()}
    form=SetupForm(request.POST if request.method=="POST" and not brand_post else None,initial=initial)
    if request.method=="POST" and form.is_valid():
        for key in form.changed_data:
            obj,_=Setting.objects.update_or_create(key=key,defaults={"value":form.cleaned_data[key]})
            audit(request,"Settings change",obj,{"value":initial[key]})
        if form.changed_data and form.cleaned_data["mfa"]!="off" and initial["mfa"]=="off":
            logout(request)
            return redirect("signin")
        messages.success(request,"Settings saved.")
        return redirect("setup")
    mapping = setting("vehicle_model_purposes", {})
    model_purpose_rows = [(model, mapping.get(model.casefold(), "")) for model in vehicle_option_values("model")]
    return render(request,"setup.html",{"office_types":[(value, Office.objects.filter(office_type=value).count()) for value, _ in office_type_choices()],"model_purpose_rows":model_purpose_rows,"purpose_choices":vehicle_option_values("purpose_of_use"),"settings_section":section,"title":section_titles[section],"page":"setup","form":form,"brand_form":brand_form,"vehicle_options":[(key, label, vehicle_option_rows(key)) for key, label in VEHICLE_OPTION_FIELDS.items()],"depreciation":DepreciationPolicy.objects.order_by("category","-effective_from"),"rates":TaxRate.objects.order_by("jurisdiction","category","-effective_from")})

@transaction.atomic
def policy(request,kind,pk=None):
    if kind=="depreciation":
        model,form_class,title=DepreciationPolicy,DepreciationForm,"Depreciation policy"
    elif kind=="tax":
        model,form_class,title=TaxRate,TaxForm,"Token tax rate"
    else:
        raise Http404
    obj=get_object_or_404(model,pk=pk) if pk else None
    if request.method == "POST" and request.POST.get("action") == "delete_policy":
        if not request.user.is_superuser:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        if obj is None:
            raise Http404
        audit(request, "Delete policy", obj, old=snapshot(obj), new={})
        obj.delete()
        messages.success(request, "Policy deleted.")
        return redirect("setup_section", section="depreciation" if kind == "depreciation" else "tax-rates")
    old=snapshot(obj)
    form=form_class(request.POST if request.method=="POST" else None,instance=obj)
    if request.method=="POST" and form.is_valid():
        obj=form.save()
        audit(request,"Settings change",obj,old)
        messages.success(request,"Policy saved.")
        return redirect("setup_section", section="depreciation" if kind == "depreciation" else "tax-rates")
    return form_page(request,title,form,page="setup",cancel="setup")

@transaction.atomic
def audits(request):
    from django.core.paginator import Paginator

    rows = Audit.objects.filter(hidden_record__isnull=True).order_by("-occurred_at", "-pk")
    query = request.GET.get("q", "").strip()[:100]
    if query:
        rows = rows.filter(Q(action__icontains=query) | Q(user__icontains=query) | Q(record_id__icontains=query))
    page_sizes = ("30", "50", "100", "200")
    page_size = request.GET.get("per_page", "30")
    if page_size not in page_sizes:
        page_size = "30"
    page = Paginator(rows, int(page_size)).get_page(request.GET.get("page"))
    if request.method == "POST":
        selected = request.POST.getlist("entry")[:int(page_size)]
        selected_ids = [int(value) for value in selected if value.isascii() and value.isdecimal() and len(value) <= 18]
        ids = list(rows.filter(pk__in=selected_ids).values_list("pk", flat=True))
        if ids:
            HiddenAuditEntry.objects.bulk_create([HiddenAuditEntry(entry_id=pk) for pk in ids])
            audit(request, "Remove audit entries from view", new={"entry_ids": ids})
            messages.success(request, f"Removed {len(ids)} audit entries from the visible list.")
        else:
            messages.error(request, "Select at least one audit entry to remove.")
        return redirect(request.get_full_path())

    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "audit.html", {
        "title": "Audit trail", "page": "audits", "rows": page, "filters": params.urlencode(),
        "page_sizes": page_sizes, "page_size": page_size,
    })



