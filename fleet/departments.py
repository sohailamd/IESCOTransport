from .dates import display_date
from collections import OrderedDict
from django.shortcuts import render
from django.utils import timezone
from .models import Office, Assignment, status_choices
from .forms import vehicle_option_values
from .security import audit
from .views import selected_statuses

HEADERS = ["S.#", "Vehicle No", "Make & Type", "Type", "Model", "Formation/ User"]


def department_sections(vehicles):
    offices = {office.pk: office for office in Office.objects.all()}
    departments = set(office.pk for office in offices.values() if office.office_type.casefold() in ("department", "departments", "directorate"))
    assignments = {row.vehicle_id: row for row in Assignment.objects.filter(end_date__isnull=True)}
    groups = {}
    for vehicle in vehicles.select_related("office").order_by("registration_no"):
        office = vehicle.office
        visited, department = set(), None
        while office.pk not in visited:
            visited.add(office.pk)
            if office.pk in departments:
                department = office
            if office.parent_id not in offices:
                break
            office = offices[office.parent_id]
        if department is None:
            department = office
        formation = vehicle.office.name if vehicle.office_id != department.pk else ""
        office = department
        assignment = assignments.get(vehicle.pk)
        user = " - ".join(value for value in (assignment.designation, assignment.name) if value) if assignment else formation or "Not assigned"
        groups.setdefault(office.name, []).append([vehicle.registration_no, vehicle.make, vehicle.model, vehicle.model_year or "—", user])
    sections, serial = [], 0
    for department in sorted(groups, key=str.casefold):
        rows = []
        for row in groups[department]:
            serial += 1
            rows.append([serial, *row])
        sections.append((department, rows))
    return sections, serial


def departments_report(request, vehicles):
    from .data_tools import export_table
    from .summary import summary_workbook
    sections, total = department_sections(vehicles)
    params = request.GET.copy()
    params.pop("format", None)
    title = "DEPARTMENT-WISE VEHICLE REPORT"
    metadata = [f"Total vehicles: {total}", f"Generated: {display_date(timezone.localdate())}"]
    output = request.GET.get("format")
    audit(request, "Generate departments report", new={"vehicles": total, "filters": dict(params.lists())})
    if output in ("pdf", "csv", "xlsx"):
        rows, group_rows, totals = [], set(), set()
        for department, entries in sections:
            group_rows.add(len(rows) + 3)
            rows.append([department, "", "", "", "", ""])
            rows.extend(entries)
            totals.add(len(rows) + 3)
            rows.append(["Sub-total", len(entries), "", "", "", ""])
        totals.add(len(rows) + 3)
        rows.append(["Grand total", total, "", "", "", ""])
        if output == "pdf":
            from .departments_pdf import departments_pdf
            return departments_pdf(request, sections, total, metadata)
        if output == "xlsx":
            from .full_vehicle_export import complete_vehicle_workbook
            summary = summary_workbook(HEADERS, rows, group_rows, totals, False, title=title, filename="iesco-departments.xlsx")
            return complete_vehicle_workbook(request, vehicles, summary)
        return export_table(request, output, "iesco-departments", title, metadata, HEADERS, rows, wide_pdf=True)
    return render(request, "departments.html", {"title": "Departments", "page": "reports", "kind": "departments", "report_title": title,
        "vehicle_links": {v.registration_no: str(v.pk) for v in vehicles}, "sections": sections, "total": total, "generated": timezone.localdate(), "headers": HEADERS, "params": params.urlencode(),
        "offices": Office.objects.all(), "statuses": status_choices(), "selected_statuses": selected_statuses(request),
        "purpose_options": vehicle_option_values("purpose_of_use")})
