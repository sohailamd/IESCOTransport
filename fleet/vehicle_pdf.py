from .dates import display_date, date_format
from datetime import date, datetime
from html import escape
from io import BytesIO

from django.conf import settings
from django.http import FileResponse
from django.utils import timezone
from PIL import Image as PillowImage, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table

from .branding import branding, logo_stream


def display(value):
    if isinstance(value, datetime) and timezone.is_aware(value):
        value = timezone.localtime(value)
    if isinstance(value, date):
        return display_date(value)
    return str(value) if value is not None and value != "" else "—"


def vehicle_pdf(request, item, details, sections, photos):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=30, rightMargin=30,
                            topMargin=26, bottomMargin=26, title=f"Vehicle report | {item.registration_no}")
    width = doc.width - 12
    ink = colors.HexColor("#182937")
    accent = colors.HexColor("#a34716")
    body = ParagraphStyle("Vehicle body", fontName="Helvetica", fontSize=10, leading=12, textColor=ink)
    heading = ParagraphStyle("Vehicle heading", parent=body, fontName="Helvetica-Bold",
                             fontSize=11, leading=14, textColor=accent)
    title = ParagraphStyle("Vehicle title", parent=body, fontName="Helvetica-Bold", fontSize=24, leading=29)

    def paragraph(value, style=body):
        return Paragraph(escape(display(value)).replace("\n", "<br/>"), style)

    brand = branding(request)
    status = next((value for label, value in details if label == "Status"), None)
    registration = escape(item.registration_no)
    if status:
        registration += ' <font size="12">· ' + escape(display(status)) + '</font>'
    header = [paragraph(brand["software_name"], heading), Paragraph(registration, title),
              paragraph("Vehicle report · " + display(timezone.localdate()))]
    if brand["software_logo"]:
        header.insert(0, Image(logo_stream(brand["software_logo"]), width=120, height=34, kind="proportional"))

    images = []
    for photo in photos:
        try:
            with photo.file.open("rb") as handle, PillowImage.open(handle) as original:
                thumbnail = ImageOps.exif_transpose(original)
                thumbnail.thumbnail((480, 300))
                data = BytesIO()
                thumbnail.convert("RGB").save(data, "JPEG", quality=85)
                data.seek(0)
            images.append(Image(data, width=140, height=83, kind="proportional"))
        except (OSError, ValueError):
            images.append(paragraph(f"{photo.label}: Photo unavailable"))

    if images:
        photo_rows = [images[index:index + 3] for index in range(0, len(images), 3)]
        gallery = Table(photo_rows, colWidths=[145] * min(3, len(images)))
        banner = Table([[header, gallery]], colWidths=[width - 450, 450],
                       style=[("VALIGN", (0, 0), (-1, -1), "TOP")])
        story = [banner]
    else:
        story = header

    def section(label, rows, widths):
        story.extend([Spacer(1, 8), paragraph(label, heading)])
        cells = [[paragraph(value) for value in row] for row in rows]
        story.append(Table(cells, colWidths=widths, style=[
            ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#afbdc8")),
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#f0f4f7")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))

    details = [(label, value) for label, value in details if label != "Status"]
    if details:
        entries = [f"{label}: {display(value)}" for label, value in details]
        section("Vehicle details", [entries[index:index + 3] for index in range(0, len(entries), 3)],
                [width / 3] * min(3, len(entries)))
    for label, records in sections:
        section(label, [[record] for record in records] or [["No records"]], [width])

    doc.build([KeepInFrame(width, doc.height - 12, story, mode="shrink")])
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename=f"vehicle-{item.registration_no}.pdf",
                        content_type="application/pdf")
