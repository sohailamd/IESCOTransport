import uuid
from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import render, redirect
from .models import Vehicle, Setting
from .security import setting, audit

PROTECTED = {"id", "registration_key", "is_deleted", "custom_details", "registration_no", "chassis_no", "engine_no", "office", "model", "make", "category", "registration_status"}

def definitions():
    return setting("vehicle_detail_fields", {})

@transaction.atomic
def detail_settings(request, dropdowns=False):
    config = definitions()
    if request.method == "POST":
        try:
            key = request.POST.get("key", "")
            action = request.POST.get("action")
            builtins = {f.name: f for f in Vehicle._meta.fields if f.name not in {"id", "registration_key", "is_deleted", "custom_details"}}
            if action == "add":
                key = "custom_" + uuid.uuid4().hex
                kind = request.POST.get("kind", "text")
                if kind not in ("text", "number", "date", "choice"):
                    raise forms.ValidationError("Choose a valid field type.")
                config[key] = {"custom": True, "kind": kind}
            elif key not in config and key not in builtins:
                raise forms.ValidationError("Unknown field.")
            row = dict(config.get(key, {}))
            if action == "delete":
                if key in PROTECTED:
                    raise forms.ValidationError("This core field is required for vehicle records.")
                row["hidden"] = True
            elif action in ("add", "save"):
                row["label"] = forms.CharField(max_length=100).clean(request.POST.get("label"))
                row["hidden"] = False
                row["choices"] = list(dict.fromkeys(line.strip() for line in request.POST.get("choices", "").splitlines() if line.strip()))
                if row.get("kind") == "choice" and not row["choices"]:
                    raise forms.ValidationError("Enter at least one dropdown choice.")
            else:
                raise forms.ValidationError("Invalid action.")
            config[key] = row
            obj, _ = Setting.objects.update_or_create(key="vehicle_detail_fields", defaults={"value": config})
            audit(request, "Manage vehicle detail fields", obj, new={"field": key, "action": action})
            messages.success(request, "Vehicle detail settings saved.")
            return redirect("vehicle_detail_settings")
        except forms.ValidationError as error:
            messages.error(request, " ".join(error.messages))
    from .forms import VEHICLE_OPTION_FIELDS, vehicle_option_rows
    rows = []
    for field in Vehicle._meta.fields:
        if field.name in {"id", "registration_key", "is_deleted", "custom_details"}:
            continue
        row = config.get(field.name, {})
        rows.append({"key": field.name, "label": row.get("label", str(field.verbose_name).capitalize()), "hidden": row.get("hidden"), "protected": field.name in PROTECTED, "custom": False})
    for key, row in config.items():
        if row.get("custom"):
            rows.append(dict(row, key=key, choices_text="\n".join(row.get("choices", []))))
    return render(request, "vehicle_detail_settings.html", {"dropdowns_only": dropdowns, ** {"title": "Dropdown options" if dropdowns else "Vehicle details settings", "page": "setup", "detail_fields": rows, "vehicle_options": [(key, label, vehicle_option_rows(key)) for key, label in VEHICLE_OPTION_FIELDS.items()]}})
