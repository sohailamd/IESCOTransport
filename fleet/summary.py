from .models import status_choices, status_value
from collections import Counter, defaultdict

from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .forms import vehicle_option_values
from .models import Office, STATUSES
from .security import audit, setting
from .views import selected_statuses

TITLE = "SUMMARY OF VEHICLES OF IESCO (AGE ANALYSIS)"


def age_summary(vehicles, current_year):
    records = vehicles.order_by().values("purpose_of_use", "model", "model_year").annotate(count=Count("pk"))
    groups = defaultdict(lambda: defaultdict(Counter))
    bands = set()
    for row in records:
        year = row["model_year"]
        band = ((year - 1) // 5) * 5 + 1 if year and 1000 <= year <= 9999 else None
        bands.add(band)
        groups[row["purpose_of_use"]][row["model"]][band] += row["count"]

    years = sorted(bands - {None}, reverse=True)
    if years and years[0] - years[-1] <= 125:
        years = list(range(years[0], years[-1] - 1, -5))
    columns = []
    for start in years:
        end = start + 4
        label = f"{start}-{end % 100:02d}" if start // 100 == end // 100 and end % 100 else f"{start}-{end}"
        if start > current_year:
            age = "Future"
        else:
            lower, upper = max(0, current_year - end), current_year - start
            age = f"({lower}-{upper} Y)" if lower != upper else f"({upper} Y)"
        columns.append((label, age))
    if None in bands:
        years.append(None)
        columns.append(("Unknown year", ""))

    def counts(counter):
        return [counter[key] for key in years] + [sum(counter.values())]

    def group_order(purpose):
        label = purpose.casefold()
        for index, prefix in enumerate(("operational", "officer", "community")):
            if label.startswith(prefix):
                return index, label
        return (3 if label else 4), label

    sections = []
    grand = Counter()
    for purpose in sorted(groups, key=group_order):
        models = groups[purpose]
        subtotal = Counter()
        rows = []
        for model in sorted(models, key=str.casefold):
            counter = models[model]
            rows.append((model or "Model not recorded", counts(counter)))
            subtotal.update(counter)
        grand.update(subtotal)
        sections.append((purpose or "Purpose not assigned", rows, counts(subtotal)))
    return columns, sections, counts(grand)


def summary_workbook(headers, rows, group_rows, total_rows, zero_as_dash, *, title=TITLE, filename="iesco-vehicle-summary.xlsx"):
    from .data_tools import cell, xlsx_response

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Summary"
    width = len(headers)
    sheet.append([title])
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    sheet.append(headers)
    for row in rows:
        sheet.append([cell(value) for value in row])
    for index in group_rows:
        sheet.merge_cells(start_row=index, start_column=1, end_row=index, end_column=width)
    for row in sheet.iter_rows(max_col=width):
        for item in row:
            if zero_as_dash and type(item.value) is int:
                item.number_format = '0;-0;"-"'
            item.alignment = Alignment(horizontal="left" if item.column == 1 else "center", vertical="center", wrap_text=True)
            if item.row in group_rows:
                item.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                item.fill = PatternFill("solid", fgColor="DCECCD")
            elif item.row in total_rows:
                item.fill = PatternFill("solid", fgColor="DCE8F3")
            if item.row in group_rows or item.row in total_rows or item.column == width:
                item.font = Font(bold=True)
    sheet["A1"].alignment = Alignment(horizontal="center")
    sheet.freeze_panes = "B4"
    sheet.column_dimensions["A"].width = 34
    for index in range(2, width + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 13
    sheet.print_title_rows = "1:3"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    return xlsx_response(workbook, filename)


def summary_report(request, vehicles):
    from .data_tools import export_table

    year = timezone.localdate().year
    zero_as_dash = setting("summary_zero_display", "dash") == "dash"
    columns, sections, total = age_summary(vehicles, year)
    params = request.GET.copy()
    params.pop("format", None)
    audit(request, "Generate report", new={"report": TITLE, "filters": dict(params.lists()), "vehicles": total[-1]})
    output = request.GET.get("format")
    if output in ("csv", "xlsx", "pdf"):
        audit(request, "Export report", new={"report": TITLE, "format": output})
        if output == "pdf":
            from .summary_pdf import summary_pdf

            return summary_pdf(request, TITLE, year, columns, sections, total, zero_as_dash=zero_as_dash)
        headers = ["Vehicle model", *[label for label, _ in columns], "Total"]
        rows = [["Age (years)", *[age for _, age in columns], ""]]
        group_rows, total_rows = set(), {1, 2, 3}
        for purpose, models, subtotal in sections:
            group_rows.add(len(rows) + 3)
            rows.append([purpose.upper(), *([""] * (len(headers) - 1))])
            rows.extend([model, *counts] for model, counts in models)
            total_rows.add(len(rows) + 3)
            rows.append(["SUB-TOTAL", *subtotal])
        total_rows.add(len(rows) + 3)
        rows.append(["GRAND TOTAL", *total])
        if output == "xlsx":
            return summary_workbook(headers, rows, group_rows, total_rows, zero_as_dash)
        if zero_as_dash:
            rows = [["-" if value == 0 else value for value in row] for row in rows]
        return export_table(request, output, "iesco-vehicle-summary", TITLE,
                            [TITLE, f"Age reference year {year}"], headers, rows)
    return render(request, "summary.html", {
        "title": "Summary", "page": "reports", "report_title": TITLE, "kind": "summary",
        "columns": columns, "column_count": len(columns) + 2, "sections": sections,
        "total": total, "year": year, "zero_as_dash": zero_as_dash, "params": params.urlencode(),
        "offices": Office.objects.order_by("name"), "statuses": status_choices(), "selected_statuses": selected_statuses(request),
        "purpose_options": vehicle_option_values("purpose_of_use"),
    })
