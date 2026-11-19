from .dates import date_format
from .money import money_excel_format
import json
import io
from datetime import date, datetime
from uuid import UUID
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from . import models
from .detail_settings import definitions
from .money import MONEY_FIELDS
from .security import decrypt


def complete_vehicle_workbook(request, vehicles, summary_response):
    from .data_tools import xlsx_response, cell
    workbook = load_workbook(summary_response.file_to_stream)
    summary_response.close()
    vehicles = list(vehicles.select_related("office").order_by("registration_no"))
    ids = [vehicle.pk for vehicle in vehicles]
    custom = {key: row.get("label", key) for key, row in definitions().items() if row.get("custom")}
    for vehicle in vehicles:
        for key in vehicle.custom_details:
            custom.setdefault(key, key)
    def value_for(obj, field):
        value = getattr(obj, field.name)
        if field.name in ("cnic", "phone", "contact_detail") and isinstance(obj, (models.Assignment, models.VehicleAuction)):
            return decrypt(value) if value and request.fleet_can_edit else ""
        if field.is_relation:
            return str(value) if value is not None else ""
        if field.choices:
            return getattr(obj, f"get_{field.name}_display")()
        if isinstance(value, datetime):
            return timezone.localtime(value).replace(tzinfo=None) if timezone.is_aware(value) else value
        if isinstance(value, UUID):
            return str(value)
        if hasattr(value, "name"):
            return value.name
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return value
    def add_sheet(name, objects, model, extras=False):
        sheet = workbook.create_sheet(name)
        fields = [field for field in model._meta.fields if field.name not in ("custom_details", "registration_key", "cnic_last4")]
        if model is models.Vehicle:
            fields.sort(key=lambda field: (field.name != "registration_no", field.name == "id"))
        headers = [str(field.verbose_name).capitalize() for field in fields]
        if model is not models.Vehicle:
            headers.insert(0, "Vehicle registration")
        if extras:
            headers.extend(custom.values())
        sheet.append(headers)
        for obj in objects:
            values = [value_for(obj, field) for field in fields]
            if model is not models.Vehicle:
                values.insert(0, obj.vehicle.registration_no)
            if extras:
                values.extend(obj.custom_details.get(key, "") for key in custom)
            sheet.append([cell(value) for value in values])
            offset = 0 if model is models.Vehicle else 1
            for index, field in enumerate(fields, 1):
                item = sheet.cell(sheet.max_row, index + offset)
                if field.name in MONEY_FIELDS:
                    item.number_format = money_excel_format(item.value)
                elif isinstance(item.value, datetime):
                    item.number_format = date_format()[2] + ' hh:mm'
                elif isinstance(item.value, date):
                    item.number_format = date_format()[2]
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for item in sheet[1]:
            item.font = Font(bold=True, color="FFFFFF")
            item.fill = PatternFill("solid", fgColor="153047")
            item.alignment = Alignment(wrap_text=True, vertical="top")
        for index, header in enumerate(headers, 1):
            sheet.column_dimensions[get_column_letter(index)].width = min(42, max(18, len(header) + 3))
    add_sheet("All vehicle details", vehicles, models.Vehicle, True)
    for name, model in [("Assignments", models.Assignment), ("Transfers", models.Transfer),
                        ("Status history", models.StatusEvent), ("Fuel logs", models.FuelLog),
                        ("Inspections", models.VehicleInspection), ("Reminders", models.Reminder),
                        ("Documents", models.Attachment), ("Auctions", models.VehicleAuction)]:
        add_sheet(name, model.objects.filter(vehicle_id__in=ids).select_related("vehicle"), model)
    from .depreciation import vehicle_depreciation
    valuation = workbook.create_sheet("Depreciation valuation")
    valuation.append(["Vehicle registration", "Calculation status", "Method", "Starting value (PKR)", "Start date", "Monthly depreciation (PKR)", "Accumulated depreciation (PKR)", "Current book value (PKR)", "Salvage value (PKR)", "As of"])
    for vehicle in vehicles:
        result = vehicle_depreciation(vehicle)
        if result["ready"]:
            from decimal import Decimal
            amount = lambda key: Decimal(result[key].replace(",", "")) if result.get(key) else None
            valuation.append([vehicle.registration_no, "Calculated", result["method"], amount("basis"), result["start"], amount("monthly"), amount("depreciation"), amount("book"), amount("salvage"), result["as_of"])
            for column in (4, 6, 7, 8, 9):
                item = valuation.cell(valuation.max_row, column)
                item.number_format = money_excel_format(item.value)
        else:
            valuation.append([vehicle.registration_no, " ".join(result["missing"])])
    valuation.freeze_panes = "A2"
    valuation.auto_filter.ref = valuation.dimensions
    for column in range(1, 11):
        valuation.column_dimensions[get_column_letter(column)].width = 26 if column != 2 else 65
    for item in valuation[1]:
        item.font = Font(bold=True, color="FFFFFF")
        item.fill = PatternFill("solid", fgColor="153047")
        item.alignment = Alignment(wrap_text=True)
    from openpyxl.drawing.image import Image as ExcelImage
    from PIL import Image as PILImage
    photos = workbook.create_sheet("Vehicle photos")
    photos.append(["Vehicle registration", "Photo label", "Photo", "File"])
    photos.column_dimensions["A"].width = 22
    photos.column_dimensions["B"].width = 30
    photos.column_dimensions["C"].width = 42
    photos.column_dimensions["D"].width = 45
    for attachment in models.Attachment.objects.filter(vehicle_id__in=ids, kind="photo").select_related("vehicle"):
        photos.append([attachment.vehicle.registration_no, attachment.label, "", attachment.file.name])
        try:
            with attachment.file.open("rb") as source, PILImage.open(source) as image:
                image.thumbnail((280, 180))
                buffer = io.BytesIO()
                image.convert("RGB").save(buffer, format="PNG")
                buffer.seek(0)
            picture = ExcelImage(buffer)
            photos.add_image(picture, f"C{photos.max_row}")
            photos.row_dimensions[photos.max_row].height = 142
        except (OSError, ValueError):
            photos.cell(photos.max_row, 3, "Photo file unavailable")
    photos.freeze_panes = "A2"
    for item in photos[1]:
        item.font = Font(bold=True, color="FFFFFF")
        item.fill = PatternFill("solid", fgColor="153047")
    details = workbook["All vehicle details"]
    workbook.move_sheet(details, offset=-workbook.index(details))
    workbook.active = 0
    return xlsx_response(workbook, "iesco-departments.xlsx")
