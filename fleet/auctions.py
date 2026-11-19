from .dates import display_date
from .dates import DateFormatMixin
from .models import status_value
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import StatusEvent, VehicleAuction
from .security import audit, decrypt, encrypt, snapshot
from .views import fleet, form_page
from django.db.models import Q


class AuctionForm(DateFormatMixin, forms.ModelForm):
    class Meta:
        model = VehicleAuction
        fields = ("auction_date", "purchaser_name", "contact_detail", "note")
        widgets = {"auction_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})}

    def clean_auction_date(self):
        value = self.cleaned_data["auction_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("Enter the date the auction took place.")
        return value


class AuctionFilterForm(DateFormatMixin, forms.Form):
    q = forms.CharField(required=False, label="Search", max_length=200)
    date_from = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, label="To", widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        start, end = data.get("date_from"), data.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("From date must be on or before To date.")
        return data


def auction_list(request):
    rows = VehicleAuction.objects.select_related("vehicle", "vehicle__office").order_by("vehicle__registration_key", "-auction_date")
    form = AuctionFilterForm(request.GET)
    valid = form.is_valid()
    if valid:
        query = form.cleaned_data["q"]
        if query:
            rows = rows.filter(Q(vehicle__registration_no__icontains=query) | Q(vehicle__make__icontains=query)
                               | Q(vehicle__model__icontains=query) | Q(vehicle__chassis_no__icontains=query)
                               | Q(vehicle__engine_no__icontains=query) | Q(purchaser_name__icontains=query))
        if form.cleaned_data["date_from"]:
            rows = rows.filter(auction_date__gte=form.cleaned_data["date_from"])
        if form.cleaned_data["date_to"]:
            rows = rows.filter(auction_date__lte=form.cleaned_data["date_to"])
    else:
        rows = rows.none()
    params = request.GET.copy()
    for key in list(params):
        if key not in ("q", "date_from", "date_to"):
            params.pop(key)
    if request.GET.get("format") == "pdf" and valid:
        from .data_tools import export_table
        headers = ["Registration", "Make / model", "Year", "Category", "Office", "Chassis / engine", "Auction date", "Purchaser"]
        include_contact = request.fleet_can_edit
        if include_contact:
            headers.append("Purchaser contact number")
        data = []
        for row in rows:
            vehicle = row.vehicle
            data.append([
                vehicle.registration_no, f"{vehicle.make} / {vehicle.model}",
                vehicle.model_year or "Not recorded", vehicle.category, vehicle.office.name,
                f"Chassis: {vehicle.chassis_no} / Engine: {vehicle.engine_no}",
                display_date(row.auction_date), row.purchaser_name,
            ])
            if include_contact:
                data[-1].append(decrypt(row.contact_detail) or "Not recorded")
        metadata = [f"Total auctioned vehicles: {len(data)}", f"Generated: {display_date(timezone.localdate())}"]
        if request.GET.get("q"):
            metadata.append("Search: " + request.GET["q"])
        for key, label in (("date_from", "From"), ("date_to", "To")):
            if form.cleaned_data[key]:
                metadata.append(f"{label}: {display_date(form.cleaned_data[key])}")
        audit(request, "Export auction summary", new={"format": "pdf", "vehicles": len(data), "filters": dict(params.lists())})
        return export_table(request, "pdf", "iesco-auction-summary", "Auctioned vehicles summary",
                            metadata, headers, data, wide_pdf=True)
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    if request.fleet_can_edit:
        for row in page:
            row.contact_display = decrypt(row.contact_detail)
    return render(request, "auctions.html", {
        "filter_form": form, "filters": params.urlencode(), "export_query": params.urlencode(),
        "title": "Auctioned vehicles", "page": "auctions",
        "rows": page,
    })


@transaction.atomic
def auction_edit(request, pk):
    if not request.fleet_can_edit:
        raise PermissionDenied
    vehicle = get_object_or_404(fleet().select_for_update(), pk=pk)
    existing = VehicleAuction.objects.filter(vehicle=vehicle).first()
    if existing is None and vehicle.status != status_value("Off Road"):
        messages.error(request, "Only Off Road vehicles can be selected for auction.")
        return redirect("auction_select")
    initial = {"contact_detail": decrypt(existing.contact_detail)} if existing else {"auction_date": timezone.localdate()}
    form = AuctionForm(request.POST if request.method == "POST" else None, instance=existing, initial=initial)
    if request.method == "POST" and form.is_valid():
        if vehicle.status == status_value("In Transit") or vehicle.transfer_set.filter(status__in=("requested", "in_transit")).exists():
            form.add_error(None, "Close the open transfer before recording the auction.")
        else:
            record = form.save(commit=False)
            record.vehicle = vehicle
            record.contact_detail = encrypt(record.contact_detail)
            record.save()
            for reminder in vehicle.reminder_set.all():
                audit(request, "Remove auctioned vehicle reminder", reminder, old=snapshot(reminder),
                      new={"reason": "Vehicle auctioned", "vehicle": str(vehicle.pk)})
                reminder.delete()
            if not existing:
                vehicle.status = status_value("Disposed")
                vehicle.save(update_fields=["status", "updated_at"])
                StatusEvent.objects.create(vehicle=vehicle, office_name=vehicle.office.name,
                                           status=status_value("Disposed"), changed_on=record.auction_date, reason="Vehicle auctioned")
                for assignment in vehicle.assignment_set.filter(end_date__isnull=True):
                    assignment.end_date = max(assignment.start_date, record.auction_date)
                    assignment.save(update_fields=["end_date", "updated_at"])
            else:
                vehicle.statusevent_set.filter(reason="Vehicle auctioned", status=status_value("Disposed")).update(changed_on=record.auction_date)
            audit(request, "Edit auction" if existing else "Record auction", record,
                  new={"vehicle": str(vehicle.pk), "auction_date": record.auction_date.isoformat()})
            return redirect("vehicle", pk=pk)
    return form_page(request, "Edit auction details" if existing else "Record auction", form, item=vehicle)


def auction_select(request):
    if not request.fleet_can_edit:
        raise PermissionDenied
    query = request.GET.get("q", "").strip()[:120]
    from .views import filtered
    matches = filtered(request).filter(auction__isnull=True, status=status_value("Off Road")).select_related("office").order_by("registration_key") if query else fleet().none()
    return render(request, "auction_select.html", {
        "title": "Select vehicle for auction", "page": "auctions", "query": query,
        "matches": matches[:25], "match_count": matches.count(),
    })
