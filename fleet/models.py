import uuid
from django.conf import settings
from django.db import models
from django.db.utils import OperationalError, ProgrammingError

class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

DEFAULT_OFFICE_TYPES = ["Division", "Sub-Division", "Circle", "Grid Station", "Store", "Other"]


def office_type_choices():
    from .security import setting
    try:
        values = setting("office_types", DEFAULT_OFFICE_TYPES)
    except (OperationalError, ProgrammingError):
        values = DEFAULT_OFFICE_TYPES
    return [(value, value) for value in sorted(values, key=str.casefold)]


class Office(Record):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    office_type = models.CharField(max_length=30, choices=office_type_choices)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=200, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.code} · {self.name}"

STATUSES = [(x,x) for x in ("On Road","Off Road","Under Maintenance","Under Repair","In Transit","Reserved","Idle","Condemned","Disposal Pending","Disposed","Stolen or Missing","Lost in Accident")]

def status_value(name):
    from .security import setting
    try:
        return setting("vehicle_status_names", {}).get(name, name)
    except (OperationalError, ProgrammingError):
        return name


def status_choices():
    from .security import setting
    try:
        values = {status_value(name) for name, _ in STATUSES}
        values.update(setting("vehicle_options:status", []))
        values.update(Vehicle.objects.values_list("status", flat=True).distinct())
        hidden = set(setting("vehicle_options_hidden:status", []))
        return [(value, value) for value in sorted(values, key=str.casefold) if value and value not in hidden]
    except (OperationalError, ProgrammingError):
        return STATUSES



def default_vehicle_status():
    return status_value("On Road")

class Vehicle(Record):
    class RegistrationStatus(models.TextChoices):
        REGISTERED = "registered", "Registered"
        UNREGISTERED = "unregistered", "Unregistered"
        APPLIED = "applied", "Applied for registration"

    registration_status = models.CharField(max_length=12, choices=RegistrationStatus.choices,
                                           default=RegistrationStatus.REGISTERED)
    custom_details = models.JSONField(default=dict, blank=True)
    registration_no = models.CharField(max_length=40, unique=True)
    registration_key = models.CharField(max_length=40, unique=True, editable=False)
    registration_city = models.CharField(max_length=80, blank=True)
    registration_province = models.CharField(max_length=80, blank=True)
    chassis_no = models.CharField(max_length=100, unique=True)
    engine_no = models.CharField(max_length=100, unique=True)
    asset_code = models.CharField(max_length=60, blank=True)
    make = models.CharField(max_length=80)
    model = models.CharField(max_length=80)
    variant = models.CharField(max_length=80, blank=True)
    model_year = models.PositiveIntegerField(null=True, blank=True)
    category = models.CharField(max_length=80)
    colour = models.CharField(max_length=40, blank=True)
    engine_cc = models.PositiveIntegerField(null=True, blank=True)
    fuel_type = models.CharField(max_length=40, blank=True)
    transmission = models.CharField(max_length=40, blank=True)
    purpose_of_use = models.CharField(max_length=150, blank=True, db_index=True)
    tyre_size = models.CharField(max_length=60, blank=True)
    rim_size = models.CharField(max_length=60, blank=True)
    seats = models.PositiveIntegerField(null=True, blank=True)
    office = models.ForeignKey(Office, on_delete=models.PROTECT)
    status = models.CharField(max_length=32, choices=status_choices, default=default_vehicle_status)
    odometer_km = models.PositiveIntegerField(default=0)
    purchase_date = models.DateField(null=True, blank=True)
    purchase_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    opening_book_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    depreciation_start_date = models.DateField(null=True, blank=True)
    salvage_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    useful_life_months = models.PositiveIntegerField(null=True, blank=True)
    depreciation_method = models.CharField(max_length=8, blank=True, choices=[("slm","Straight-line"),("wdv","Written-down value")])
    supplier = models.CharField(max_length=100, blank=True)
    tender_ref = models.CharField(max_length=80, blank=True)
    invoice_no = models.CharField(max_length=80, blank=True)
    funding_source = models.CharField(max_length=80, blank=True)
    owner_name = models.CharField(max_length=100, blank=True)
    registration_book_no = models.CharField(max_length=80, blank=True)
    warranty_start = models.DateField(null=True, blank=True)
    warranty_end = models.DateField(null=True, blank=True)
    tank_capacity_litres = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    barcode_value = models.CharField(max_length=80, blank=True)
    remarks = models.TextField(blank=True)
    is_deleted = models.BooleanField(default=False)

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if self._state.adding or fields is None or "model" in fields:
            from .security import setting

            purposes = setting("vehicle_model_purposes", {})
            key = self.model.casefold()
            if self._state.adding or fields is not None or key in purposes:
                self.purpose_of_use = purposes.get(key, "")
            elif type(self).objects.filter(pk=self.pk).exclude(model=self.model).exists():
                self.purpose_of_use = ""
            if fields is not None:
                kwargs["update_fields"] = {*fields, "purpose_of_use"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.registration_no

class StatusEvent(Record):
    office_name = models.CharField(max_length=150, blank=True)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    status = models.CharField(max_length=32, choices=status_choices)
    changed_on = models.DateField()
    reason = models.CharField(max_length=180)
    reference_no = models.CharField(max_length=80, blank=True)
    remarks = models.TextField(blank=True)

class Assignment(Record):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    office = models.ForeignKey(Office, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=100, blank=True)
    employee_id = models.CharField(max_length=60, blank=True)
    cnic = models.CharField(max_length=220, blank=True)
    cnic_last4 = models.CharField(max_length=4, blank=True)
    phone = models.CharField(max_length=220, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    handover_odometer = models.PositiveIntegerField(default=0)
    note = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["vehicle"], condition=models.Q(end_date__isnull=True), name="single_active_assignment")]

class Transfer(Record):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    source = models.ForeignKey(Office, on_delete=models.PROTECT, related_name="outgoing")
    destination = models.ForeignKey(Office, on_delete=models.PROTECT, related_name="incoming")
    reason = models.CharField(max_length=200)
    order_no = models.CharField(max_length=80, blank=True)
    gate_pass_no = models.CharField(max_length=80, blank=True)
    dispatched_on = models.DateTimeField(null=True, blank=True)
    received_on = models.DateTimeField(null=True, blank=True)
    prior_status = models.CharField(max_length=32, blank=True)
    status = models.CharField(max_length=12, default="requested", choices=[(x,x.replace("_"," ").title()) for x in ("requested","in_transit","received","cancelled")])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["vehicle"], condition=models.Q(status__in=["requested","in_transit"]), name="single_open_transfer")]

class FuelLog(Record):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    recorded_on = models.DateField()
    distance_km = models.PositiveIntegerField(null=True, blank=True)
    odometer_km = models.PositiveIntegerField()
    litres = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    fuel_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)


class VehicleInspection(Record):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    inspected_on = models.DateField()
    inspector = models.CharField(max_length=120)
    location = models.CharField(max_length=160)
    odometer_km = models.PositiveIntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=24, choices=[
        ("satisfactory", "Satisfactory"), ("follow_up", "Follow-up required"),
        ("unsafe", "Unsafe"),
    ])
    notes = models.TextField()


class Attachment(Record):
    inspection = models.ForeignKey(VehicleInspection, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="photos")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    label = models.CharField(max_length=120)
    kind = models.CharField(max_length=25, choices=[(x,x.title()) for x in ("photo","registration","insurance","fitness","route permit","emission","purchase","other")])
    file = models.FileField(upload_to="fleet", max_length=180)
    expiry = models.DateField(null=True, blank=True)

class Reminder(Record):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT)
    title = models.CharField(max_length=150)
    due_date = models.DateField(db_index=True)
    priority = models.CharField(max_length=12, choices=[(x,x) for x in ("Normal","High")], default="Normal")
    completed_on = models.DateField(null=True, blank=True)
    completion_note = models.TextField(blank=True)

class Setting(Record):
    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField()

class DepreciationPolicy(Record):
    category = models.CharField(max_length=80)
    method = models.CharField(max_length=8, choices=[("slm","Straight-line"),("wdv","Written-down value")])
    useful_life_months = models.PositiveIntegerField(null=True, blank=True)
    salvage_rule = models.CharField(max_length=12, choices=[(x,x.title()) for x in ("zero","fixed","percent")])
    salvage_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    wdv_rate = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    effective_from = models.DateField()

class TaxRate(Record):
    jurisdiction = models.CharField(max_length=60, choices=[(x,x) for x in ("ICT","Punjab","Sindh","KPK","Balochistan","GB","AJK")])
    category = models.CharField(max_length=80)
    period = models.CharField(max_length=20, choices=[(x,x.title()) for x in ("annual","half-yearly","quarterly","monthly")])
    basis = models.CharField(max_length=20, choices=[(x,x.replace("_"," ").title()) for x in ("flat","cc_slab","seat","tonne","custom")])
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    slab_from = models.PositiveIntegerField(null=True, blank=True)
    slab_to = models.PositiveIntegerField(null=True, blank=True)
    due_date_rule = models.CharField(max_length=120)
    late_fee_type = models.CharField(max_length=20, choices=[(x,x.replace("_"," ").title()) for x in ("none","flat","percent_monthly","fixed_daily")])
    late_fee_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    grace_days = models.PositiveIntegerField(default=0)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    source_reference = models.CharField(max_length=160)

class SecurityProfile(Record):
    class FleetRole(models.TextChoices):
        VIEWER = "viewer", "Viewer"
        EDITOR = "editor", "Fleet editor"

    fleet_role = models.CharField(max_length=12, choices=FleetRole.choices, blank=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    otp_secret = models.CharField(max_length=220, blank=True)
    otp_step = models.BigIntegerField(default=-1)
    password_changed = models.DateTimeField(auto_now_add=True)
    last_login_ip = models.GenericIPAddressField(null=True)

class PasswordHistory(Record):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    password_hash = models.CharField(max_length=250)

class LoginAttempt(Record):
    identity = models.CharField(max_length=254, unique=True)
    failures = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

class Audit(models.Model):
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.CharField(max_length=150)
    ip_address = models.CharField(max_length=64)
    user_agent = models.CharField(max_length=500)
    action = models.CharField(max_length=60)
    record_type = models.CharField(max_length=80, blank=True)
    record_id = models.CharField(max_length=64, blank=True)
    old_value = models.JSONField(default=dict)
    new_value = models.JSONField(default=dict)
    request_path = models.CharField(max_length=300)

class ImportBatch(Record):
    dataset = models.CharField(max_length=30)
    file_name = models.CharField(max_length=255)
    file_hash = models.CharField(max_length=64)
    rows_total = models.PositiveIntegerField()
    rows_ok = models.PositiveIntegerField()
    rows_failed = models.PositiveIntegerField(default=0)
    imported_by = models.CharField(max_length=150)
    status = models.CharField(max_length=20, default="committed")


class HiddenAuditEntry(models.Model):
    entry = models.OneToOneField(Audit, on_delete=models.PROTECT, related_name="hidden_record")
    hidden_at = models.DateTimeField(auto_now_add=True)


class VehicleAuction(Record):
    vehicle = models.OneToOneField(Vehicle, on_delete=models.PROTECT, related_name="auction")
    auction_date = models.DateField(db_index=True)
    purchaser_name = models.CharField(max_length=150)
    contact_detail = models.TextField(blank=True)
    note = models.TextField(blank=True)
