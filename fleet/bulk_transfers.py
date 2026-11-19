from .dates import DateFormatMixin
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from .models import Vehicle, Office, Transfer
from .forms import add_office_hierarchy
from .security import audit

class BulkTransferForm(DateFormatMixin, forms.Form):
    destination = forms.ModelChoiceField(queryset=Office.objects.filter(is_active=True))
    reason = forms.CharField(max_length=200)
    order_no = forms.CharField(max_length=80, required=False)
    gate_pass_no = forms.CharField(max_length=80, required=False)

@transaction.atomic
def bulk_transfer(request):
    if not request.fleet_can_edit:
        raise PermissionDenied
    if request.method != "POST":
        return redirect("vehicle_list")
    ids = set(request.POST.getlist("vehicle"))
    try:
        vehicles = list(Vehicle.objects.select_for_update().filter(pk__in=ids, is_deleted=False).order_by("registration_no"))
    except (ValidationError, ValueError):
        vehicles = []
    if not ids or len(vehicles) != len(ids):
        messages.error(request, "Select valid vehicles to transfer.")
        return redirect("vehicle_list")
    form = BulkTransferForm(request.POST if request.POST.get("confirm") else None)
    if request.POST.get("confirm") and form.is_valid():
        destination = form.cleaned_data["destination"]
        blocked = [v.registration_no for v in vehicles if hasattr(v, "auction") or v.office_id == destination.pk or
                   Transfer.objects.filter(vehicle=v, status__in=("requested", "in_transit")).exists()]
        if blocked:
            form.add_error(None, "Cannot transfer these vehicles: " + ", ".join(blocked) + ". Check auctions, open transfers, or matching destination.")
        else:
            for vehicle in vehicles:
                move = Transfer.objects.create(vehicle=vehicle, source=vehicle.office, **form.cleaned_data)
                audit(request, "Request bulk transfer", move)
            messages.success(request, f"Requested transfers for {len(vehicles)} vehicles. Dispatch and receive them in Transfers.")
            return redirect("transfers")
    add_office_hierarchy(form)
    return render(request, "bulk_transfer.html", {"title":"Transfer selected vehicles", "page":"transfers", "form":form,"vehicles":vehicles})

@transaction.atomic
def bulk_transfer_step(request):
    if not request.fleet_can_edit:
        raise PermissionDenied
    if request.method != "POST":
        return redirect("transfers")
    ids = set(request.POST.getlist("transfer"))
    try:
        rows = list(Transfer.objects.select_for_update().filter(pk__in=ids).select_related("vehicle", "destination"))
    except (ValidationError, ValueError):
        rows = []
    step = request.POST.get("step")
    allowed = {"dispatch": {"requested"}, "receive": {"in_transit"}, "cancel": {"requested", "in_transit"}}
    if not ids or len(rows) != len(ids) or step not in allowed:
        messages.error(request, "Select transfers and a valid action.")
        return redirect("transfers")
    blocked = [row.vehicle.registration_no for row in rows if row.status not in allowed[step] or row.vehicle.is_deleted or
               hasattr(row.vehicle, "auction") or (step != "cancel" and not row.destination.is_active)]
    if blocked:
        messages.error(request, "No changes made. Selected action is unavailable for: " + ", ".join(blocked))
        return redirect("transfers")
    from .views import transfer_step
    for row in rows:
        response = transfer_step(request, row.pk, step)
        if response.status_code != 302:
            transaction.set_rollback(True)
            return response
    return redirect("transfers")
