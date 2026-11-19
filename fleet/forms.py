from .dates import DateFormatMixin
from .models import status_value
import io
import re
import uuid
from PIL import Image, ImageOps, UnidentifiedImageError
from django import forms
from django.core.files.base import ContentFile
from django.utils import timezone
from .models import Office, Vehicle, StatusEvent, Assignment, Transfer, Reminder, Attachment, DepreciationPolicy, TaxRate
from .models import FuelLog, VehicleInspection
from .security import setting

def add_office_hierarchy(form):
    """Render every office selector in tree order without changing eligible offices."""
    from .templatetags.office_tree import hierarchical_offices
    fields = [field for field in form.fields.values()
              if isinstance(field, forms.ModelChoiceField) and field.queryset.model is Office]
    if not fields:
        return
    tree = hierarchical_offices(Office.objects.all())
    for field in fields:
        allowed = set(field.queryset.values_list("pk", flat=True))
        choices = [("", field.empty_label)] if field.empty_label is not None else []
        choices.extend((node["office"].pk,
                        f'{node["indent"]}{node["branch"]}{node["office"].name} ({node["office"].office_type}; {node["office"].code})')
                       for node in tree if node["office"].pk in allowed)
        field.widget.choices = choices
        field.widget.attrs["data-office-typeahead"] = ""
        import json
        field.widget.attrs["data-office-parents"] = json.dumps({str(node["office"].pk): str(node["office"].parent_id or "") for node in tree})
        field.widget.attrs["data-office-types"] = json.dumps({str(node["office"].pk): node["office"].office_type for node in tree if node["office"].pk in allowed})


def plate_key(value):
    return re.sub(r"[\s-]", "", value).upper()

class OfficeForm(DateFormatMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.office_type
        if current and current not in dict(self.fields["office_type"].choices):
            self.fields["office_type"].choices = [*self.fields["office_type"].choices, (current, current)]

    class Meta:
        model = Office
        fields = ["code","name","office_type","parent","address","phone","email","is_active"]

    def clean_parent(self):
        parent = self.cleaned_data["parent"]
        node = parent
        while node:
            if node.pk == self.instance.pk:
                raise forms.ValidationError("An office cannot be its own ancestor.")
            node = node.parent
        return parent

VEHICLE_OPTION_FIELDS = {
    "status": "Status",
    "model": "Model",
    "model_year": "Model year",
    "category": "Category",
    "make": "Make",
    "registration_city": "Registration city",
    "fuel_type": "Fuel type",
    "transmission": "Transmission",
    "purpose_of_use": "Purpose of use",
    "tyre_size": "Tyre size",
    "rim_size": "Rim size",
}

VEHICLE_OPTION_FIELDS = dict(sorted(VEHICLE_OPTION_FIELDS.items(), key=lambda item: item[1].casefold()))


def vehicle_option_values(key):
    if key == "status":
        from .models import status_choices
        return [value for value, _ in status_choices() if value not in setting("vehicle_options_hidden:status", [])]
    values = set(Vehicle.objects.order_by().values_list(key, flat=True).distinct())
    values.update(setting(f"vehicle_options:{key}", []))
    values.difference_update({None, ""})
    values.difference_update(setting(f"vehicle_options_hidden:{key}", []))
    return sorted(values, key=str.casefold) if key != "model_year" else sorted(values, reverse=True)


def vehicle_option_rows(key):
    from django.db.models import Count
    counts = dict(Vehicle.objects.filter(is_deleted=False).values(key).annotate(total=Count("pk")).values_list(key, "total"))
    return [(value, counts.get(value, 0)) for value in vehicle_option_values(key)]


def add_vehicle_dropdowns(form):
    for key in VEHICLE_OPTION_FIELDS.keys() & form.fields.keys():
        field = form.fields[key]
        choices = [("", "Select " + VEHICLE_OPTION_FIELDS[key].lower())]
        values = vehicle_option_values(key)
        current = getattr(form.instance, key, None)
        if current not in (None, "") and current not in values:
            values = [current, *values]
        choices.extend((value, value) for value in values)
        field.widget = forms.Select(choices=choices)


class VehicleForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = Vehicle
        exclude = ["is_deleted","status","purpose_of_use","custom_details"]

    def __init__(self, data=None, *args, **kwargs):
        if data is not None and "registration_status" not in data:
            data = data.copy()
            instance = kwargs.get("instance")
            data["registration_status"] = instance.registration_status if instance else Vehicle.RegistrationStatus.REGISTERED
        super().__init__(data, *args, **kwargs)
        from .detail_settings import definitions, PROTECTED
        for key, config in definitions().items():
            if config.get("custom"):
                if config.get("hidden"):
                    continue
                kind = config.get("kind", "text")
                kwargs = {"required": False, "label": config["label"], "initial": self.instance.custom_details.get(key)}
                if kind == "choice":
                    values = list(config.get("choices", []))
                    current = self.instance.custom_details.get(key)
                    if current and current not in values:
                        values.append(current)
                    field = forms.ChoiceField(choices=[("", "---------"), *[(v, v) for v in values]], **kwargs)
                elif kind == "number":
                    field = forms.DecimalField(**kwargs)
                elif kind == "date":
                    field = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), **kwargs)
                else:
                    field = forms.CharField(**kwargs)
                self.fields[key] = field
            elif key in self.fields:
                self.fields[key].label = config.get("label", self.fields[key].label)
                if config.get("hidden") and key not in PROTECTED:
                    self.fields[key].disabled = True
                    self.fields[key].widget = forms.HiddenInput()
        self.fields["registration_no"].help_text = "For an unregistered vehicle, enter a unique temporary reference."
        self.fields["office"].queryset = Office.objects.filter(is_active=True) | Office.objects.filter(pk=self.instance.office_id)
        if not self.instance._state.adding:
            self.fields["office"].disabled = True

    def save(self, commit=True):
        from .detail_settings import definitions
        instance = super().save(commit=False)
        values = dict(instance.custom_details)
        for key, config in definitions().items():
            if config.get("custom") and key in self.cleaned_data:
                value = self.cleaned_data[key]
                values[key] = str(value) if value is not None else ""
        instance.custom_details = values
        if commit:
            instance.save()
            self.save_m2m()
        return instance

    def clean_registration_no(self):
        value = self.cleaned_data["registration_no"].strip()
        key = plate_key(value)
        if not key or len(key)>40:
            raise forms.ValidationError("Enter a registration number.")
        patterns = {"letters4":r"[A-Z]+\d{4}", "letters3":r"[A-Z]+\d{3}", "letters_any":r"[A-Z]+\d+", "city4":r"[A-Z]{2,3}\d{4}"}
        pattern = (patterns.get(setting("plate_format","free"))
                   if self.cleaned_data.get("registration_status") == Vehicle.RegistrationStatus.REGISTERED else None)
        if pattern and not re.fullmatch(pattern,key):
            raise forms.ValidationError("The registration does not match the configured plate format.")
        if Vehicle.objects.filter(registration_key=key).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This registration is already in the register.")
        self.instance.registration_key = key
        if setting("plate_case","upper") == "upper":
            value = value.upper()
        if pattern:
            letters, digits = re.fullmatch(r"([A-Za-z]+)(\d+)",re.sub(r"[\s-]","",value)).groups()
            separator = setting("plate_separator","-")
            value = letters + ("" if separator == "none" else separator) + digits
        return value

class StatusForm(DateFormatMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [(value, value) for value in vehicle_option_values("status")]

    class Meta:
        model = StatusEvent
        fields = ["status","changed_on","reason","reference_no","remarks"]

    def clean_status(self):
        status = self.cleaned_data["status"]
        if status == status_value("In Transit"):
            raise forms.ValidationError("Dispatch the vehicle from its transfer record.")
        return status

class AssignmentForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ["name","designation","employee_id","cnic","phone","start_date","handover_odometer","note"]
        widgets = {"cnic":forms.TextInput(attrs={"maxlength":15}),"phone":forms.TextInput(attrs={"maxlength":30})}

    def clean_cnic(self):
        value = self.cleaned_data["cnic"].replace("-","").strip()
        if value and not re.fullmatch(r"[0-9]{13}",value):
            raise forms.ValidationError("Enter a 13-digit CNIC.")
        return value

class TransferForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ["destination","reason","order_no","gate_pass_no"]

    def __init__(self,*args,source=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["destination"].queryset = Office.objects.filter(is_active=True).exclude(pk=source)
        self.fields["destination"].label_from_instance = lambda office: f"{office.name} ({office.code})"

class ReminderForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = Reminder
        fields = ["title","due_date","priority"]

class AttachmentForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = Attachment
        fields = ["label","kind","file","expiry"]

    def clean(self):
        data = super().clean()
        file = data.get("file")
        kind = data.get("kind")
        if not file or not kind:
            return data
        photo = kind == "photo"
        limit = setting("photo_limit",5) if photo else setting("document_limit",10)
        if file.size > limit*1024*1024:
            self.add_error("file",f"Maximum upload size is {limit} MB.")
            return data
        if photo:
            try:
                with Image.open(file) as image:
                    if image.format not in ("JPEG","PNG") or image.width*image.height > 25_000_000:
                        raise ValueError()
                    image = ImageOps.exif_transpose(image).convert("RGB")
                    image.thumbnail((1800,1800), Image.Resampling.LANCZOS)
                    image.info.clear()
                    buffer = io.BytesIO()
                    image.save(buffer, "JPEG", quality=82, optimize=True, progressive=True)
                data["file"] = ContentFile(buffer.getvalue(),name=f"{uuid.uuid4().hex}.jpg")
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                self.add_error("file","Choose a valid JPEG or PNG image.")
        else:
            raw = file.read()
            if not raw.startswith(b"%PDF-") or not raw.rstrip().endswith(b"%%EOF"):
                self.add_error("file","Choose a valid PDF.")
            else:
                data["file"] = ContentFile(raw,name=f"{uuid.uuid4().hex}.pdf")
        return data

class FuelLogForm(DateFormatMixin, forms.ModelForm):
    distance_km = forms.IntegerField(min_value=0, label="Kilometres to add",
                                     help_text="Enter 0 for a fuel-only entry.")
    litres = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0.01, required=False)
    fuel_cost = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                   label="Fuel cost (PKR)")

    class Meta:
        model = FuelLog
        fields = ["recorded_on", "distance_km", "litres", "fuel_cost", "notes"]

    def clean(self):
        data = super().clean()
        if data.get("fuel_cost") is not None and data.get("litres") is None:
            self.add_error("litres", "Enter the litres purchased when recording a fuel cost.")
        return data


class InspectionPhotoInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class InspectionPhotoField(forms.FileField):
    widget = InspectionPhotoInput(attrs={"accept": "image/jpeg,image/png"})

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if len(files) > 10:
            raise forms.ValidationError("Upload up to 10 photos per inspection.")
        cleaned = []
        for upload in files:
            form = AttachmentForm({"label": "Inspection photo", "kind": "photo"}, {"file": upload})
            if not form.is_valid():
                raise forms.ValidationError(form.errors.get("file", ["Could not read the inspection photo."]))
            cleaned.append(form.cleaned_data["file"])
        return cleaned


class VehicleInspectionForm(DateFormatMixin, forms.ModelForm):
    odometer_km = forms.IntegerField(min_value=0, max_value=2147483647, label="Latest odometer reading (km)", help_text="Enter the vehicle’s current total kilometres. Saving updates the vehicle throughout the system.")
    photos = InspectionPhotoField(required=False, help_text="Select up to 10 JPEG or PNG photos.")

    class Meta:
        model = VehicleInspection
        fields = ["inspected_on", "inspector", "location", "odometer_km", "outcome", "notes", "photos"]


class DepreciationForm(DateFormatMixin, forms.ModelForm):
    apply_to_all = forms.BooleanField(required=False, label="Apply to all vehicles", help_text="Fleet-wide policy takes priority over category and vehicle method, life and salvage settings. Purchase values and commencement dates remain vehicle-specific.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].required = False
        self.fields["category"].help_text = "Only required when Apply to all vehicles is unchecked."
        self.fields["apply_to_all"].initial = self.instance.category == "*" if not self.instance._state.adding else True
        if self.instance.category == "*":
            self.initial["category"] = ""
        self.order_fields(["apply_to_all", "category", "method", "useful_life_months", "salvage_rule", "salvage_value", "wdv_rate", "effective_from"])

    class Meta:
        model = DepreciationPolicy
        exclude = []

    def clean(self):
        data = super().clean()
        if data.get("apply_to_all"):
            data["category"] = "*"
        elif not data.get("category") or data.get("category") == "*":
            self.add_error("category", "Enter a category or select Apply to all vehicles.")
        if data.get("method") == "slm" and not data.get("useful_life_months"):
            self.add_error("useful_life_months","Enter the useful life for straight-line depreciation.")
        rate = data.get("wdv_rate")
        if data.get("method") == "wdv" and (rate is None or not 0 < rate <= 100):
            self.add_error("wdv_rate","Enter a percentage greater than 0 and at most 100.")
        salvage = data.get("salvage_value")
        if data.get("salvage_rule") in ("fixed","percent") and (salvage is None or salvage < 0 or (data["salvage_rule"] == "percent" and salvage > 100)):
            self.add_error("salvage_value","Enter a valid amount or percentage.")
        return data

class TaxForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = TaxRate
        exclude = []

    def clean(self):
        data = super().clean()
        start, end = data.get("effective_from"), data.get("effective_to")
        if start and end and end < start:
            self.add_error("effective_to","The end date must be on or after the start date.")
        if data.get("basis") in ("cc_slab","custom"):
            lower, upper = data.get("slab_from"), data.get("slab_to")
            if lower is None or upper is None or lower > upper:
                self.add_error("slab_to","Enter a valid slab range.")
        for key in ("amount","late_fee_amount"):
            if data.get(key) is not None and data[key] < 0:
                self.add_error(key,"Enter a nonnegative amount.")
        return data

class SetupForm(DateFormatMixin, forms.Form):
    date_format = forms.ChoiceField(label="System date format", initial="d/M/Y", choices=[("d/M/Y", "18/Nov/2026"), ("d/m/Y", "18/11/2026"), ("m/d/Y", "11/18/2026"), ("Y-m-d", "2026-11-18")])
    plate_format = forms.ChoiceField(choices=[("free","Free text"),("city4","City code + 4 digits"),("letters4","Letters + 4 digits"),("letters3","Letters + 3 digits"),("letters_any","Letters + any digits")],initial="free")
    plate_separator = forms.ChoiceField(choices=[("-","Dash"),(" ","Space"),("none","None")],initial="-")
    plate_case = forms.ChoiceField(choices=[("upper","Uppercase"),("typed","As typed")],initial="upper")
    fiscal_start = forms.TypedChoiceField(label="Financial year start", choices=list(enumerate(("January","February","March","April","May","June","July","August","September","October","November","December"),1)),coerce=int,initial=7)
    report_year = forms.ChoiceField(choices=[("financial","Financial year"),("calendar","Calendar year")],initial="financial")
    depreciation_period = forms.ChoiceField(choices=[(x,x.title()) for x in ("monthly","quarterly","annually")],initial="monthly")
    depreciation_method = forms.ChoiceField(choices=[("slm","Straight-line"),("wdv","Written-down value"),("category","Per category")],initial="slm")
    idle_days = forms.IntegerField(min_value=1,initial=90)
    password_length = forms.IntegerField(min_value=12,max_value=64,initial=12)
    password_expiry = forms.IntegerField(label="Password expiry in days (0 disables expiry)",min_value=0,initial=90)
    password_history = forms.IntegerField(min_value=1,max_value=20,initial=5)
    lockout_attempts = forms.IntegerField(min_value=3,initial=5)
    lockout_minutes = forms.IntegerField(min_value=1,initial=15)
    idle_minutes = forms.IntegerField(label="Session idle limit in minutes",min_value=1,initial=15)
    absolute_hours = forms.IntegerField(label="Session lifetime in hours",min_value=1,initial=8)
    mfa = forms.ChoiceField(label="Authenticator policy",choices=[("off","Off"),("admin","Admin only"),("everyone","Everyone")],initial="admin")
    photo_limit = forms.IntegerField(label="Photo limit (MB)",min_value=1,max_value=10,initial=5)
    document_limit = forms.IntegerField(label="Document limit (MB)",min_value=1,max_value=20,initial=10)
    reminder_days = forms.IntegerField(label="Dashboard reminder window (days)",min_value=1,initial=60)
    summary_zero_display = forms.ChoiceField(
        label="Summary report zero counts",
        choices=[("dash", "Show as dash (-)"), ("zero", "Show as zero (0)")],
        initial="dash",
    )
    audit_retention = forms.ChoiceField(choices=[("7","7 years"),("10","10 years"),("permanent","Permanent")],initial="7")


