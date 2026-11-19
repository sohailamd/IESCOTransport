from .dates import display_date, date_format
from .money import money_excel_format
from .money import display_money_rows, money_column
from .models import status_choices, status_value
import csv
import hashlib
import io
from contextlib import closing
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path
from html import escape

from django.conf import settings
from django.contrib import messages
from django.db import connection, transaction
from django.http import FileResponse, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as ExcelImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import mm
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import Image as PDFImage, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from .branding import branding, logo_stream
from .forms import OfficeForm, VehicleForm, AssignmentForm, vehicle_option_values
from .models import ImportBatch, Office, StatusEvent, Vehicle, Reminder, STATUSES
from .security import audit, crypt, encrypt, setting
from .views import filtered, selected_statuses

def parse_import_date(value):
    try:
        return datetime.strptime(value, date_format()[0]).date()
    except ValueError:
        return date.fromisoformat(value)

def cell(value):
    if isinstance(value,(date,datetime)):
        if isinstance(value, datetime) and timezone.is_aware(value):
            value = timezone.localtime(value)
        return display_date(value)
    if isinstance(value,str) and value != "-" and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    return value

def xlsx_response(wb,name):
    output=io.BytesIO()
    wb.save(output)
    output.seek(0)
    return FileResponse(output,as_attachment=True,filename=name,content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

def reports(request):
    kind=request.GET.get("kind","register")
    if kind == "departments":
        from .departments import departments_report
        return departments_report(request, filtered(request))
    if kind == "summary":
        from .summary import summary_report

        return summary_report(request, filtered(request))
    title="Fleet status" if kind=="status" else "Vehicle register"
    queryset=filtered(request).select_related("office")
    headers=["Registration","Make","Model","Category","Office","Status","Odometer (km)","Latest status reason"]
    fields=[f for f in Vehicle._meta.fields if f.name not in {"registration_no","registration_key","is_deleted","office","id","custom_details"}]
    if kind=="status":
        from django.db.models import OuterRef, Subquery
        latest=StatusEvent.objects.filter(vehicle=OuterRef("pk")).order_by("-changed_on","-created_at")
        queryset=queryset.annotate(latest_reason=Subquery(latest.values("reason")[:1]))
        rows=[[v.registration_no,v.make,v.model,v.category,v.office.name,v.status,v.odometer_km,v.latest_reason] for v in queryset]
    else:
        headers=["Registration no","Office"]+[str(f.verbose_name).capitalize() for f in fields]
        rows=[[v.registration_no,v.office.name]+[getattr(v,f.name) for f in fields] for v in queryset]
    vehicle_ids = [str(vehicle.pk) for vehicle in queryset]
    reference="TMS-"+uuid.uuid4().hex[:12].upper()
    now=timezone.localtime()
    month=setting("fiscal_start",7)
    year=now.year-(now.month<month)
    report_year=f"{year}–{year+1}" if setting("report_year","financial")=="financial" else str(now.year)
    selected_office=request.GET.get("office","")
    office_name=next((o.name for o in Office.objects.all() if str(o.pk)==selected_office),"All offices")
    purpose = request.GET.get("purpose_of_use", "__all__")
    purpose_label = "All" if purpose == "__all__" else purpose or "Not recorded"
    status_label = ", ".join(selected_statuses(request)) or "All"
    filters=f'Purpose of use: {purpose_label} | Office: {office_name} | Status: {status_label} | Search: {request.GET.get("q") or "All"}'
    metadata=[reference,display_date(now),request.user.username,report_year,filters]
    audit(request,"Generate report",new={"reference":reference,"report":title,"filters":filters})
    export_columns = {str(index): label for index, label in enumerate(headers)}
    preferred = {"Registration", "Registration no", "Make", "Model", "Model year",
                 "Office", "Status", "Odometer km", "Odometer (km)"}
    export_defaults = {key for key, label in export_columns.items() if label in preferred}
    format = request.GET.get("format", "")
    export_headers, export_rows = headers, rows
    if request.method == "POST":
        format = request.POST.get("format", "")
        requested = set(request.POST.getlist("column"))
        indexes = [index for index in range(len(headers)) if str(index) in requested]
        scope = request.POST.get("scope")
        selected = set(request.POST.getlist("vehicle"))
        export_headers = [headers[index] for index in indexes]
        export_rows = [[row[index] for index in indexes] for vehicle_id, row in zip(vehicle_ids, rows)
                       if scope == "matching" or (scope == "selected" and vehicle_id in selected)]
        if not export_headers or not export_rows:
            messages.error(request, "Select at least one column and one vehicle to print or download.")
            format = ""
    if request.method == "POST" and format == "print":
        audit(request, "Print report", new={"reference": reference, "columns": export_headers, "count": len(export_rows)})
        return render(request, "office_print.html", {
            "title": title, "metadata": metadata, "headers": export_headers,
            "rows": [[cell(value) if isinstance(value, date) else value for value in row] for row in display_money_rows(export_headers, export_rows)],
        })
    if format in ("csv", "xlsx", "pdf"):
        audit(request, "Export report", new={"reference":reference,"format":format})
        return export_table(request, format, reference.lower(), title, metadata, export_headers,
                            export_rows, wide_pdf=True)
    preview = [(vehicle_id, [cell(value) if isinstance(value, date) else value for value in row])
               for vehicle_id, row in zip(vehicle_ids[:100], display_money_rows(headers, rows[:100]))]
    return render(request, "reports.html", {
        "title": "Reports", "report_title": title, "page": "reports", "metadata": metadata,
        "headers": headers, "rows": preview, "total": len(rows), "offices": Office.objects.order_by("name"),
        "purpose_options": vehicle_option_values("purpose_of_use"),
        "statuses": status_choices(), "selected_statuses": selected_statuses(request), "kind": kind, "export_columns": export_columns, "export_defaults": export_defaults,
    })


def export_table(request, format, filename, title, metadata, headers, rows, *, wide_pdf=False, vehicle_summary=(), inline_pdf_header=False):
    if format != "xlsx":
        rows = display_money_rows(headers, rows)
    brand = branding(request)
    name, logo = brand["software_name"], brand["software_logo"]
    if format=="csv":
        response=HttpResponse(content_type="text/csv; charset=utf-8",headers={"Content-Disposition":f'attachment; filename="{filename}.csv"'})
        output=csv.writer(response)
        output.writerow([cell(v) for v in metadata + [name]])
        output.writerow(headers)
        output.writerows([cell(v) for v in row] for row in rows)
        return response
    if format=="xlsx":
        wb=Workbook(write_only=True)
        sheet=wb.create_sheet(title)
        if logo:
            image = ExcelImage(logo_stream(logo))
            scale = min(1, 144 / image.width, 48 / image.height)
            image.width *= scale
            image.height *= scale
            sheet.add_image(image, "A1")
            for _ in range(4):
                sheet.append([None])
        sheet.append([cell(v) for v in metadata + [name]])
        sheet.append(headers)
        from openpyxl.cell import WriteOnlyCell
        for row in rows:
            cells = []
            for header, value in zip(headers, row):
                item = WriteOnlyCell(sheet, value=cell(value))
                if money_column(header):
                    item.number_format = money_excel_format(item.value)
                cells.append(item)
            sheet.append(cells)
        return xlsx_response(wb,filename+".xlsx")
    if format=="pdf":
        output=io.BytesIO()
        style=getSampleStyleSheet()
        text_style=style["BodyText"]
        text_style.fontSize = min(11, max(5, 80 / len(headers))) if wide_pdf else 12
        text_style.leading = text_style.fontSize * 1.2
        for key in ("Heading1", "Heading2"):
            style[key].fontSize = 12
            style[key].leading = 15
            style[key].alignment = TA_CENTER
        page_margin = 8 * mm
        doc = SimpleDocTemplate(output, pagesize=landscape(A4) if wide_pdf else A4, title=title,
                                leftMargin=page_margin, rightMargin=page_margin,
                                topMargin=page_margin, bottomMargin=page_margin)
        table_width = doc.width - 12  # ReportLab frames have 6 pt of padding on each side.
        story = []
        if inline_pdf_header:
            for key in ("Heading1", "Heading2"):
                style[key].alignment = 0
            heading = [Paragraph(escape(name), style["Heading2"]),
                       Paragraph(escape(title), style["Heading1"]),
                       Paragraph(escape(" · ".join(metadata)), text_style)]
            if logo:
                image = PDFImage(logo_stream(logo), width=100, height=42, kind="proportional")
                image.hAlign = "LEFT"
                heading_table = Table([[image, heading]], colWidths=[114, table_width - 114])
            else:
                heading_table = Table([[heading]], colWidths=[table_width])
            heading_table.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            story.extend([heading_table, Spacer(1, 12)])
        else:
            if logo:
                image = PDFImage(logo_stream(logo), width=144, height=54, kind="proportional")
                image.hAlign = "CENTER"
                story.append(image)
            story.extend([Paragraph(escape(name), style["Heading2"]),
                          Paragraph(escape(title), style["Heading1"]),
                          Paragraph(escape(" · ".join(metadata)), text_style), Spacer(1, 8)])
        if vehicle_summary:
            info_style = style["Normal"]
            info_style.fontSize = 10
            info_style.leading = 13
            entries = [
                Paragraph(f"<b>{escape(label)}</b><br/>{escape(str(value))}", info_style)
                for label, value in vehicle_summary
            ]
            summary = Table([entries[index:index + 4] for index in range(0, len(entries), 4)],
                            colWidths=[table_width / 4] * 4, style=[
                                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#aab8c4")),
                                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f3f6f8")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("TOPPADDING", (0, 0), (-1, -1), 5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ])
            story.extend([summary, Spacer(1, 10)])
        columns_per_table = len(headers) if wide_pdf else 4
        for index in range(0, len(headers), columns_per_table):
            end = index + columns_per_table
            columns = headers[index:end]
            weights = [3 if column == "Office hierarchy" else 1 for column in columns]
            widths = [table_width * weight / sum(weights) for weight in weights]
            values = [columns] + [[cell(value) for value in row[index:end]] for row in rows]
            paragraphs = [
                [Paragraph(escape(str(value)) if value is not None else "", text_style) for value in row]
                for row in values
            ]
            table = LongTable(paragraphs, colWidths=widths, repeatRows=1, splitInRow=1)
            table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.5,colors.black),("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eeeeee")),("VALIGN",(0,0),(-1,-1),"TOP")]))
            if wide_pdf:
                table.setStyle(TableStyle([("LEFTPADDING", (0,0), (-1,-1), 2), ("RIGHTPADDING", (0,0), (-1,-1), 2)]))
            story += [table,Spacer(1,12)]
        doc.build(story)
        output.seek(0)
        return FileResponse(output,as_attachment=True,filename=filename+".pdf",content_type="application/pdf")

HEADERS = {
    "Offices": "office_code office_name parent_office_code office_type address phone email is_active".split(),
    "Vehicles": "registration_no registration_city registration_province chassis_no engine_no asset_code make model variant model_year category colour engine_cc fuel_type transmission seats purchase_date purchase_price opening_book_value salvage_value useful_life_months depreciation_method status office_code assignee_name assignee_designation assignee_cnic assignment_date odometer_km registration_book_no owner_name insurer insurance_policy_no insurance_expiry token_tax_due_date fitness_expiry warranty_expiry tank_capacity_litres photo_file_name remarks".split(),
}

def build_workbook():
    wb=Workbook()
    wb.active.title="Read_Me"
    wb.active.append(["Import Offices before Vehicles. Keep the headers unchanged. Use DD/MMM/YYYY for dates (e.g. 16/Nov/2026)."])
    settings_sheet=wb.create_sheet("Settings")
    settings_sheet.append(["Setting","Default"])
    from .forms import SetupForm
    for key,field in SetupForm.base_fields.items():
        settings_sheet.append([key,field.initial])
    for name,columns in HEADERS.items():
        sheet=wb.create_sheet(name)
        sheet.append(columns)
        sheet.freeze_panes="A2"
        from openpyxl.styles import Font, PatternFill
        for cell in sheet[1]:
            cell.font=Font(bold=True,color="FFFFFF")
            cell.fill=PatternFill("solid",fgColor="252421")
    return wb

def workbook(request):
    audit(request,"Export import template")
    return xlsx_response(build_workbook(),"TMS_Setup_and_Import_Templates.xlsx")

def read_rows(raw,name,dataset):
    if name.lower().endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(entry.file_size for entry in archive.infolist())>50*1024*1024:
                raise ValueError("The spreadsheet expands beyond 50 MB.")
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True,keep_links=False)
        try:
            sheet=wb[dataset] if dataset in wb.sheetnames else wb.active
            if sheet.max_column and sheet.max_column>len(HEADERS[dataset]):
                raise ValueError("Unexpected worksheet columns.")
            records=list(sheet.iter_rows(max_row=min(sheet.max_row or 10002,10002),max_col=len(HEADERS[dataset]),values_only=True))
        finally:
            wb.close()
    elif name.lower().endswith(".csv"):
        records=list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    else:
        raise ValueError("Choose an Excel .xlsx or UTF-8 CSV file.")
    if len(records)>10001:
        raise ValueError("Upload at most 10,000 rows per batch.")
    if not records or list(records[0])!=HEADERS[dataset]:
        raise ValueError("Use the supplied column headers in their original order.")
    rows=[]
    for line,record in enumerate(records[1:],2):
        if any(v not in (None,"") for v in record):
            values=[v.date().isoformat() if isinstance(v,datetime) else str(v).strip() if v is not None else "" for v in record]
            if len(values)!=len(HEADERS[dataset]):
                raise ValueError(f"Row {line} has an unexpected number of columns.")
            rows.append((line,dict(zip(HEADERS[dataset],values))))
    if not rows:
        raise ValueError("The file does not contain any records.")
    return rows

def process_rows(request,dataset,rows):
    errors=[]
    pending=list(rows)
    while pending:
        deferred=[]
        for line,row in pending:
            try:
                if any(v.casefold()=="n/a" for v in row.values()):
                    raise ValueError("Leave unknown values blank instead of entering N/A.")
                if dataset=="Offices":
                    code=row["parent_office_code"]
                    parent=Office.objects.filter(code=code).first() if code else None
                    if code and not parent:
                        if any(other["office_code"]==code for _,other in pending):
                            deferred.append((line,row))
                            continue
                        raise ValueError("Parent office code does not exist.")
                    active=row["is_active"].lower()
                    if active not in ("","1","0","true","false","yes","no"):
                        raise ValueError("Enter true or false for is_active.")
                    form=OfficeForm({**row,"name":row["office_name"],"code":row["office_code"],"parent":parent.pk if parent else "","is_active":active in ("","1","true","yes")})
                    if not form.is_valid():
                        raise ValueError(form.errors.as_text())
                    office=form.save(commit=False)
                    office.phone=encrypt(office.phone)
                    office.save()
                    audit(request,"Create office",office)
                else:
                    import_vehicle(request,row)
            except ValueError as error:
                errors.append(f"Row {line}: {error}")
        if len(deferred)==len(pending):
            errors.extend(f"Row {line}: the parent office is part of an unresolved hierarchy." for line,_ in deferred)
            break
        pending=deferred
    return errors

def import_vehicle(request,row):
    office=Office.objects.filter(code=row["office_code"],is_active=True).first()
    if not office:
        raise ValueError("An active office code is required.")
    status=row["status"] or status_value("On Road")
    if status not in dict(status_choices()) or status==status_value("In Transit"):
        raise ValueError("Choose a valid status or record dispatch through Transfers.")
    if row["photo_file_name"]:
        raise ValueError("Clear photo_file_name and upload documents and photos from the vehicle dossier.")
    try:
        dates={k:parse_import_date(row[k]) for k in ("assignment_date","insurance_expiry","fitness_expiry","token_tax_due_date") if row[k]}
    except ValueError:
        raise ValueError("Enter a date like 16/Nov/2026.")
    form=VehicleForm({**row,"office":office.pk,"warranty_end":row["warranty_expiry"],"odometer_km":row["odometer_km"] or 0})
    if not form.is_valid():
        raise ValueError(form.errors.as_text())
    assignment_form=None
    if row["assignee_name"]:
        assignment_form=AssignmentForm({"name":row["assignee_name"],"designation":row["assignee_designation"],"cnic":row["assignee_cnic"],"start_date":dates.get("assignment_date"),"handover_odometer":row["odometer_km"] or 0})
        if not assignment_form.is_valid():
            raise ValueError(assignment_form.errors.as_text())
    vehicle=form.save(commit=False)
    vehicle.status=status
    vehicle.save()
    StatusEvent.objects.create(vehicle=vehicle,office_name=vehicle.office.name,status=status,changed_on=timezone.localdate(),reason="Vehicle imported")
    if assignment_form:
        record=assignment_form.save(commit=False)
        record.office=office
        record.vehicle=vehicle
        record.cnic_last4=record.cnic[-4:]
        record.cnic=encrypt(record.cnic)
        record.save()
        audit(request,"Record assignment",record)
    for key,title in (("insurance_expiry","Insurance expiry"),("fitness_expiry","Fitness expiry"),("token_tax_due_date","Token tax due")):
        if key in dates:
            Reminder.objects.create(vehicle=vehicle,title=title,due_date=dates[key])
    audit(request,"Register vehicle",vehicle)

def import_data(request):
    context={"title":"Import data","page":"import_data","datasets":HEADERS}
    if request.method=="POST":
        upload=request.FILES.get("file")
        dataset=request.POST.get("dataset","")
        commit=request.POST.get("mode")=="commit"
        if not upload or dataset not in HEADERS or upload.size>8*1024*1024:
            context["errors"]=["Choose a supported dataset and a file no larger than 8 MB."]
        else:
            raw=upload.read()
            digest=hashlib.sha256(raw).hexdigest()
            try:
                rows=read_rows(raw,upload.name,dataset)
                with transaction.atomic():
                    errors=process_rows(request,dataset,rows)
                    if errors or not commit:
                        transaction.set_rollback(True)
                    else:
                        record=ImportBatch.objects.create(dataset=dataset,file_name=upload.name,file_hash=digest,rows_total=len(rows),rows_ok=len(rows),imported_by=request.user.username)
                        audit(request,"Import committed",record)
                if errors or not commit:
                    audit(request,"Import validation",new={"dataset":dataset,"rows":len(rows),"errors":len(errors)})
                context.update(errors=errors,checked=len(rows),committed=commit and not errors)
            except Exception as error:
                import logging
                if not isinstance(error,ValueError):
                    logging.getLogger(__name__).exception("Import failed")
                context["errors"]=[str(error) if isinstance(error,ValueError) else "Could not read or validate the file."]
    return render(request,"import.html",context)

def backup_bytes():
    with tempfile.TemporaryDirectory(dir=settings.DATA) as temporary:
        target=Path(temporary)/"fleet.sqlite3"
        connection.ensure_connection()
        with closing(sqlite3.connect(target)) as replica:
            connection.connection.backup(replica)
        output=io.BytesIO()
        with zipfile.ZipFile(output,"w",zipfile.ZIP_DEFLATED) as archive:
            archive.write(target,"fleet.sqlite3")
            for file in Path(settings.MEDIA_ROOT).rglob("*"):
                if file.is_file():
                    archive.write(file,"media/"+file.relative_to(settings.MEDIA_ROOT).as_posix())
        return crypt().encrypt(output.getvalue())

def backup_page(request):
    if request.method=="POST":
        audit(request,"Create encrypted backup")
        return FileResponse(io.BytesIO(backup_bytes()),as_attachment=True,filename=f"iesco-{timezone.localdate()}.tms",content_type="application/octet-stream")
    return render(request,"backup.html",{"title":"Backup","page":"backup"})


