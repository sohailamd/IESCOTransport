import io
from html import escape
from django.http import FileResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, Table, TableStyle, Image
from .branding import branding, logo_stream


def departments_pdf(request, sections, total, metadata):
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), leftMargin=14*mm, rightMargin=14*mm,
                            topMargin=12*mm, bottomMargin=15*mm, title="Department-wise vehicle report")
    navy, teal = colors.HexColor("#153047"), colors.HexColor("#225e63")
    normal = ParagraphStyle("Cell", fontName="Helvetica", fontSize=9, leading=12, textColor=navy, alignment=0)
    bold = ParagraphStyle("Bold", parent=normal, fontName="Helvetica-Bold")
    heading = ParagraphStyle("Title", parent=bold, fontSize=17, leading=22, spaceAfter=6)
    white = ParagraphStyle("White", parent=bold, textColor=colors.white)
    brand = branding(request)
    group_style = ParagraphStyle("Group", parent=white, alignment=1)
    report_info = [Paragraph(escape(brand["software_name"]), bold), Spacer(1, 5),
                   Paragraph("Department-wise vehicle report", heading),
                   Paragraph(escape(" | ".join(metadata)), normal)]
    story = []
    if brand["software_logo"]:
        logo = Image(logo_stream(brand["software_logo"]), width=100, height=48, kind="proportional")
        masthead = Table([[logo, report_info]], colWidths=[120, doc.width-132])
        masthead.setStyle(TableStyle([("VALIGN", (0,0), (-1,-1), "MIDDLE"),
                                     ("LEFTPADDING", (0,0), (-1,-1), 0),
                                     ("RIGHTPADDING", (0,0), (-1,-1), 12)]))
        story.append(masthead)
    else:
        story.extend(report_info)
    story.append(Spacer(1, 14))
    headers = ["S.#", "Vehicle No", "Make & Type", "Type", "Model", "Formation / User"]
    data = [[Paragraph(h, white) for h in headers]]
    commands = [("BACKGROUND", (0,0), (-1,0), navy), ("VALIGN", (0,0), (-1,-1), "TOP"),
                ("LEFTPADDING", (0,0), (-1,-1), 8), ("RIGHTPADDING", (0,0), (-1,-1), 8),
                ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 7),
                ("GRID", (0,0), (-1,-1), .5, colors.HexColor("#8c9eab"))]
    for name, rows in sections:
        index = len(data)
        data.append([Paragraph(escape(name), group_style), "", "", "", "", ""])
        commands.extend([("SPAN", (0,index), (-1,index)), ("BACKGROUND", (0,index), (-1,index), teal),
                         ("NOSPLIT", (0,index), (-1,index+1))])
        for number, row in enumerate(rows):
            index = len(data)
            data.append([Paragraph(escape(str(value)), normal) for value in row])
            if number % 2 == 0:
                commands.append(("BACKGROUND", (0,index), (-1,index), colors.HexColor("#f4f7fa")))
        index = len(data)
        data.append([Paragraph(f"Sub-total: {len(rows)} vehicles", bold), "", "", "", "", ""])
        commands.extend([("SPAN", (0,index), (-1,index)), ("BACKGROUND", (0,index), (-1,index), colors.HexColor("#eaf0f5"))])
    index = len(data)
    data.append([Paragraph(f"Grand total: {total} vehicles", white), "", "", "", "", ""])
    commands.extend([("SPAN", (0,index), (-1,index)), ("BACKGROUND", (0,index), (-1,index), navy)])
    width = doc.width - 12
    table = LongTable(data, colWidths=[width*v for v in (.055,.12,.245,.14,.08,.36)], repeatRows=1)
    table.setStyle(TableStyle(commands))
    story.append(table)
    def footer(canvas, document):
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(navy)
        canvas.drawString(14*mm, 9*mm, "Department-wise vehicle report")
        canvas.drawRightString(283*mm, 9*mm, f"Page {document.page}")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename="iesco-departments.pdf", content_type="application/pdf")
