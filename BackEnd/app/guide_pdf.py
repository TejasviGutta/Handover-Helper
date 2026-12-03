"""Render validated guides as paginated PDFs without sending binary data to the model."""
from datetime import date
from html import escape
from io import BytesIO
import re
import unicodedata

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.files.redact import redact_sensitive_text
from app.guide_generation import GuideDocument, MISSING

RED = colors.HexColor("#e31937")
DARK = colors.HexColor("#1b1632")
MUTED = colors.HexColor("#515165")
LINE = colors.HexColor("#dedde5")
MARGIN = 56


def filename(project: str, *, approved: bool = False) -> str:
    normalized = unicodedata.normalize("NFKD", project).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9]+", "_", normalized).strip("_")[:80].rstrip("_")
    return f"{name or 'Project'}_Handover_Guide{'_Approved' if approved else ''}.pdf"


def approved_document(project: str, content: str) -> GuideDocument:
    safe = redact_sensitive_text(content)
    sections: dict[str, list[str]] = {}
    heading = "Approved guide content"
    for paragraph in re.split(r"\n\s*\n", safe):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if paragraph.startswith("## ") and "\n" not in paragraph:
            heading = paragraph[3:].strip() or heading
        else:
            sections.setdefault(heading, []).append(paragraph)
    return GuideDocument(project, date.today(), sections, status="Approved guide")


def render_pdf(document: GuideDocument) -> bytes:
    output = BytesIO()
    pdf = SimpleDocTemplate(
        output, pagesize=letter, title=f"{document.project} - Handover Guide",
        author="Handover Helper", leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=MARGIN, bottomMargin=MARGIN,
    )
    styles = {
        "brand": ParagraphStyle("brand", fontName="Helvetica-Bold", fontSize=15, leading=20, textColor=RED),
        "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=32, leading=37, textColor=DARK),
        "project": ParagraphStyle("project", fontName="Helvetica", fontSize=20, leading=26, textColor=MUTED),
        "section": ParagraphStyle(
            "section", fontName="Helvetica-Bold", fontSize=15, leading=20,
            textColor=DARK, spaceBefore=17, spaceAfter=7, keepWithNext=True,
        ),
        "body": ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=15, textColor=DARK, spaceAfter=7),
        "label": ParagraphStyle("label", fontName="Helvetica-Bold", fontSize=10.5, leading=15, textColor=DARK),
    }

    def paragraph(text: str, style: str = "body", *, bullet: bool = False) -> Paragraph:
        text = "".join(char for char in text if char in "\n\t" or ord(char) >= 32)
        return Paragraph(
            escape(text).replace("\n", "<br/>"), styles[style],
            bulletText="•" if bullet else None,
        )

    metadata = Table(
        [
            [paragraph("Generated", "label"), paragraph(document.generated_on.isoformat())],
            [paragraph("Status", "label"), paragraph(document.status)],
        ],
        colWidths=[110, pdf.width - 110],
    )
    metadata.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEABOVE", (0, 0), (-1, 0), 2, RED),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story = [
        paragraph("Handover Helper", "brand"), Spacer(1, 116),
        paragraph("Handover Guide", "title"), Spacer(1, 13),
        paragraph(document.project, "project"), Spacer(1, 34), metadata, Spacer(1, 18),
    ]
    if document.status == "AI-generated draft":
        story.append(paragraph("Prepared from handover records and redacted documents. Review before sharing."))
    story.append(PageBreak())

    bullet_style = ParagraphStyle("list", parent=styles["body"], leftIndent=14, bulletIndent=1)
    styles["list"] = bullet_style
    for name, entries in document.sections.items():
        story.append(paragraph(name, "section"))
        if not entries:
            story.append(paragraph(MISSING))
            continue
        for entry in entries:
            story.append(paragraph(entry, "list", bullet=True))

    def page_details(canvas, doc):
        width, height = letter
        canvas.setStrokeColor(LINE)
        canvas.line(MARGIN, 40, width - MARGIN, 40)
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 26, document.status)
        canvas.drawRightString(width - MARGIN, 26, f"Page {doc.page}")
        if doc.page > 1:
            canvas.setFillColor(RED)
            canvas.drawString(MARGIN, height - 35, "Handover Helper")

    pdf.build(story, onFirstPage=page_details, onLaterPages=page_details)
    data = output.getvalue()
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("PDF rendering did not produce a complete document")
    return data
