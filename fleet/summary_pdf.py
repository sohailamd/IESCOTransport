import io
from html import escape

from django.http import FileResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, A3, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle

from .branding import branding, logo_stream


def summary_pdf(request, title, year, columns, sections, totals, *, zero_as_dash):
    output = io.BytesIO()
    navy = colors.HexColor("#153047")
    teal = colors.HexColor("#225E63")
    slate = colors.HexColor("#546B7C")
    rule = colors.HexColor("#DAE4EB")
    pale = colors.HexColor("#EEF5F8")
    alt = colors.HexColor("#F7FAFC")
    white = colors.white
    brand = branding(request)
    logo = ImageReader(logo_stream(brand["software_logo"])) if brand["software_logo"] else None
    last = len(columns) + 1
    page_size = landscape(A3 if len(columns) > 15 else A4)
    doc = SimpleDocTemplate(output, pagesize=page_size, title=title,
                            leftMargin=28, rightMargin=28, topMargin=80, bottomMargin=37)
    width = doc.width - 12
    model_width = min(185, width * .24)
    count_width = (width - model_width - 52) / max(len(columns), 1)
    widths = [model_width, *([count_width] * len(columns)), 52] if columns else [width - 52, 52]

    heading = ParagraphStyle("Column", fontName="Helvetica-Bold", fontSize=9, leading=11,
                             alignment=TA_CENTER, textColor=white)
    age_style = ParagraphStyle("Age", fontSize=8, leading=10, alignment=TA_CENTER, textColor=navy)
    model_style = ParagraphStyle("Model", fontSize=9, leading=11, textColor=navy)
    section_style = ParagraphStyle("Purpose", fontName="Helvetica-Bold", fontSize=9, leading=11, textColor=white)
    data = [
        ["VEHICLE MODEL", *[Paragraph(escape(label), heading) for label, _ in columns], "TOTAL"],
        ["Age in years", *[Paragraph(escape(age), age_style) for _, age in columns], ""],
    ]
    styles = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TEXTCOLOR", (0, 0), (-1, -1), navy),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 1), (-1, 1), pale),
        ("TEXTCOLOR", (0, 1), (-1, 1), slate),
        ("LINEAFTER", (last, 0), (last, -1), .4, rule),
    ]
    for purpose, models, subtotal in sections:
        group_row = len(data)
        data.append([Paragraph(escape(purpose.upper()), section_style), *([""] * last)])
        styles.extend([
            ("SPAN", (0, group_row), (-1, group_row)),
            ("BACKGROUND", (0, group_row), (-1, group_row), teal),
            ("NOSPLIT", (0, group_row), (-1, group_row + 1)),
        ])
        for index, (model, counts) in enumerate(models):
            row = len(data)
            data.append([Paragraph(escape(model), model_style), *counts])
            styles.extend([
                ("BACKGROUND", (0, row), (-1, row), white if index % 2 == 0 else alt),
                ("BACKGROUND", (last, row), (last, row), pale),
                ("FONTNAME", (last, row), (last, row), "Helvetica-Bold"),
                ("LINEBELOW", (0, row), (-1, row), .35, rule),
            ])
        row = len(data)
        data.append(["SUB-TOTAL", *subtotal])
        styles.extend([
            ("BACKGROUND", (0, row), (-1, row), pale),
            ("FONTNAME", (0, row), (-1, row), "Helvetica-Bold"),
            ("NOSPLIT", (0, row - 1), (-1, row)),
        ])
    row = len(data)
    data.append(["GRAND TOTAL", *totals])
    styles.extend([
        ("BACKGROUND", (0, row), (-1, row), navy),
        ("TEXTCOLOR", (0, row), (-1, row), white),
        ("FONTNAME", (0, row), (-1, row), "Helvetica-Bold"),
        ("TOPPADDING", (0, row), (-1, row), 6),
        ("BOTTOMPADDING", (0, row), (-1, row), 6),
    ])
    if sections:
        styles.append(("NOSPLIT", (0, row - 1), (-1, row)))
    if zero_as_dash:
        data = [["-" if value == 0 else value for value in row] for row in data]
    table = LongTable(data, colWidths=widths, repeatRows=2, style=TableStyle(styles))

    def page_chrome(canvas, document):
        page_width, page_height = document.pagesize
        left, right = 34, page_width - 34
        title_left = left
        if logo:
            canvas.drawImage(logo, left, page_height - 65, width=77, height=36,
                             preserveAspectRatio=True, anchor="w", mask="auto")
            title_left += 91
        canvas.setFillColor(navy)
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(title_left, page_height - 43, title)
        canvas.setFillColor(slate)
        canvas.setFont("Helvetica", 9)
        canvas.drawString(title_left, page_height - 59, f"Model-year bands | Age reference year {year}")
        canvas.setStrokeColor(rule)
        canvas.line(left, 28, right, 28)
        canvas.drawString(left, 16, "IESCO Transport | Fleet reports")
        canvas.drawRightString(right, 16, f"Page {document.page}")

    doc.build([table], onFirstPage=page_chrome, onLaterPages=page_chrome)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename="iesco-vehicle-summary.pdf", content_type="application/pdf")
