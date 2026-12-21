"""PDF generation for transaction exports."""
from datetime import datetime, timezone
from html import escape
from io import BytesIO
import math
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _cell(value: Any, style: ParagraphStyle) -> Paragraph:
    if value is None or value == "":
        value = "-"
    text = str(value).encode("latin-1", "replace").decode("latin-1")
    return Paragraph(escape(text), style)


def _plain_text(value: Any) -> str:
    return str(value if value not in (None, "") else "-").encode("latin-1", "replace").decode("latin-1")


class ShapContributionChart(Flowable):
    def __init__(self, contributions: list[dict[str, Any]], width: float):
        super().__init__()
        self.contributions = contributions
        self.width = width
        self.height = max(34, 22 * len(contributions) + 10)

    def draw(self):
        canvas = self.canv
        center = min(220, self.width * 0.48)
        chart_width = max(80, self.width - center - 110)
        max_value = max(
            (abs(float(item.get("contribution") or 0)) for item in self.contributions),
            default=1,
        ) or 1
        canvas.setStrokeColor(colors.HexColor("#9AAAB8"))
        canvas.line(center, 4, center, self.height - 4)
        for index, item in enumerate(self.contributions):
            y = self.height - 18 - index * 22
            contribution = float(item.get("contribution") or 0)
            bar_width = abs(contribution) / max_value * chart_width / 2
            x = center if contribution >= 0 else center - bar_width
            color = colors.HexColor("#C64F54") if contribution >= 0 else colors.HexColor("#218A77")
            canvas.setFillColor(colors.HexColor("#27394A"))
            canvas.setFont("Helvetica", 7)
            canvas.drawRightString(center - chart_width / 2 - 7, y + 2, _plain_text(item.get("feature")))
            canvas.setFillColor(color)
            canvas.rect(x, y - 2, bar_width, 10, fill=1, stroke=0)
            canvas.setFillColor(colors.HexColor("#263746"))
            canvas.setFont("Helvetica", 7)
            canvas.drawString(
                center + chart_width / 2 + 8,
                y + 2,
                f"{contribution:+.1f} pts ({_plain_text(item.get('value'))})",
            )


class TransactionNetworkDiagram(Flowable):
    def __init__(self, graph: dict[str, Any], width: float):
        super().__init__()
        self.graph = graph
        self.width = width
        self.height = 195

    def draw(self):
        canvas = self.canv
        nodes = self.graph.get("nodes") or []
        edges = self.graph.get("edges") or []
        if not nodes:
            return

        cx = self.width / 2
        cy = 105
        radius_x = max(65, min(self.width * 0.34, 160))
        radius_y = 55
        positioned = {}
        peers = [node for node in nodes if node.get("role") == "peer"]
        for node in nodes:
            role = node.get("role")
            if role == "origin":
                point = (55, cy)
            elif role == "destination":
                point = (self.width - 55, cy)
            else:
                index = peers.index(node)
                angle = ((index + 1) / (len(peers) + 1)) * 3.14159 - 1.5708
                point = (cx + math.sin(angle) * radius_x, cy + (radius_y if index % 2 == 0 else -radius_y))
            positioned[str(node.get("id"))] = (node, point[0], point[1])

        canvas.setLineWidth(0.8)
        for edge in edges:
            source = positioned.get(str(edge.get("source")))
            target = positioned.get(str(edge.get("target")))
            if not source or not target:
                continue
            sx, sy, tx, ty = source[1], source[2], target[1], target[2]
            active = bool(edge.get("is_current"))
            canvas.setStrokeColor(colors.HexColor("#C64F54") if active else colors.HexColor("#668096"))
            canvas.setLineWidth(1.8 if active else 0.8)
            if not active:
                canvas.setDash(3, 2)
            canvas.line(sx, sy, tx, ty)
            canvas.setDash()
            angle = math.atan2(ty - sy, tx - sx)
            arrow_x = tx - 16 * math.cos(angle)
            arrow_y = ty - 16 * math.sin(angle)
            canvas.setFillColor(colors.HexColor("#C64F54") if active else colors.HexColor("#668096"))
            path = canvas.beginPath()
            path.moveTo(arrow_x, arrow_y)
            path.lineTo(arrow_x - 6 * math.cos(angle - 0.5), arrow_y - 6 * math.sin(angle - 0.5))
            path.lineTo(arrow_x - 6 * math.cos(angle + 0.5), arrow_y - 6 * math.sin(angle + 0.5))
            path.close()
            canvas.drawPath(path, fill=1, stroke=0)
            if active:
                canvas.setFillColor(colors.HexColor("#263746"))
                canvas.setFont("Helvetica", 7)
                canvas.drawCentredString(
                    (sx + tx) / 2,
                    (sy + ty) / 2 + 6,
                    f"{_plain_text(edge.get('type'))}  INR {_plain_text(edge.get('amount'))}",
                )

        for node, x, y in positioned.values():
            role = node.get("role")
            fill = "#E6F1F4" if role in {"origin", "destination"} else "#EDF1F5"
            stroke = "#C64F54" if node.get("is_high_risk") else "#218A77"
            canvas.setFillColor(colors.HexColor(fill))
            canvas.setStrokeColor(colors.HexColor(stroke))
            canvas.setLineWidth(1.5)
            canvas.circle(x, y, 13, fill=1, stroke=1)
            canvas.setFillColor(colors.HexColor("#263746"))
            canvas.setFont("Helvetica-Bold", 6)
            canvas.drawCentredString(x, y - 2, _plain_text(role or "peer").upper()[:6])
            label = _plain_text(node.get("label"))
            if len(label) > 22:
                label = label[:19] + "..."
            canvas.setFont("Helvetica", 6.5)
            canvas.drawCentredString(x, y - 24, label)

        metrics = self.graph.get("metrics") or {}
        canvas.setFillColor(colors.HexColor("#607487"))
        canvas.setFont("Helvetica", 7)
        canvas.drawString(
            0,
            4,
            f"Accounts: {metrics.get('connected_accounts', len(nodes))}   "
            f"Related links: {metrics.get('related_transactions', len(edges))}   "
            f"Repeat counterparties: {metrics.get('repeat_counterparty', 0)}",
        )


def generate_transactions_pdf(transactions: list[dict[str, Any]]) -> bytes:
    """Create a paginated, downloadable transaction report."""
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=14 * mm,
        leftMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="SmartPay Guard Transaction Report",
        author="SmartPay Guard",
    )
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle(
        "TransactionCell",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=6.5,
        leading=8,
        textColor=colors.HexColor("#17212B"),
        spaceAfter=0,
    )
    header_style = ParagraphStyle(
        "TransactionHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )
    title_style = ParagraphStyle(
        "TransactionTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        alignment=0,
        textColor=colors.HexColor("#153248"),
        spaceAfter=4,
    )

    columns = (
        ("Transaction ID", "id"),
        ("Recorded at", "recorded_at"),
        ("Type", "type"),
        ("Amount (INR)", "amount"),
        ("Origin", "nameOrig"),
        ("Destination", "nameDest"),
        ("Risk", "risk_level"),
        ("Score", "risk_score"),
        ("Review", "review_status"),
    )
    table_data = [[_cell(label, header_style) for label, _ in columns]]
    for transaction in transactions:
        table_data.append(
            [_cell(transaction.get(key), cell_style) for _, key in columns]
        )
    if not transactions:
        table_data.append([_cell("No transactions available.", cell_style)] + [""] * (len(columns) - 1))

    table = Table(
        table_data,
        colWidths=(23 * mm, 31 * mm, 18 * mm, 22 * mm, 48 * mm, 48 * mm, 19 * mm, 16 * mm, 24 * mm),
        repeatRows=1,
        hAlign="LEFT",
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#153248")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D2DC")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EFF4F7")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    document.build(
        [
            Paragraph("SmartPay Guard Transaction Report", title_style),
            Paragraph(f"Generated {escape(generated_at)} · {len(transactions)} transactions", cell_style),
            Spacer(1, 8),
            table,
        ]
    )
    return buffer.getvalue()


def generate_transaction_detail_pdf(transaction: dict[str, Any]) -> bytes:
    """Create a PDF report for one personal transaction detail."""
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"Transaction {transaction.get('id', '-')}",
        author="SmartPay Guard",
    )
    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "DetailBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#17212B"),
        spaceAfter=0,
    )
    label_style = ParagraphStyle(
        "DetailLabel",
        parent=body_style,
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#607487"),
    )
    title_style = ParagraphStyle(
        "DetailTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#153248"),
        spaceAfter=4,
    )

    def row(label: str, value: Any) -> list[Paragraph]:
        return [_cell(label, label_style), _cell(value, body_style)]

    summary = [
        row("Transaction ID", transaction.get("id")),
        row("Recorded at", transaction.get("recorded_at")),
        row("Method / type", transaction.get("type")),
        row("Amount (INR)", transaction.get("amount")),
        row("Risk level", transaction.get("risk_level")),
        row("Risk score", f"{transaction.get('risk_score', '-')} / 100"),
        row("Confidence", f"{transaction.get('confidence', '-')}%"),
        row("Review status", transaction.get("review_status")),
    ]
    summary_table = Table(summary, colWidths=(42 * mm, 120 * mm), hAlign="LEFT")
    summary_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D2DC")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF4F7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))

    account_rows = [
        row("Origin account", transaction.get("nameOrig")),
        row("Origin balance", f"{transaction.get('oldbalanceOrg', '-')} -> {transaction.get('newbalanceOrig', '-')}"),
        row("Destination account", transaction.get("nameDest")),
        row("Dataset step", transaction.get("step")),
    ]
    account_table = Table(account_rows, colWidths=(42 * mm, 120 * mm), hAlign="LEFT")
    account_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D2DC")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF4F7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))

    signal_rows = [
        row("Pattern heuristic", f"{transaction.get('pattern_score', '-')}%"),
        row(transaction.get("anomaly_method") or "Anomaly signal", f"{transaction.get('anomaly_score', '-')}%"),
        row("Network signal", f"{transaction.get('network_score', '-')}%"),
    ]
    signal_table = Table(signal_rows, colWidths=(42 * mm, 120 * mm), hAlign="LEFT")
    signal_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D2DC")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF4F7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))

    reasons = transaction.get("reasons") or []
    reasons_text = "<br/>".join(
        f"{index}. {escape(str(reason))}"
        for index, reason in enumerate(reasons, start=1)
    ) or "-"
    note = transaction.get("analyst_note") or "-"
    ai = transaction.get("ai_analysis") or {}
    shap_contributions = transaction.get("shap_contributions") or []
    triggered_rules = transaction.get("triggered_rules") or []
    network_graph = transaction.get("network_graph") or {}

    story = [
        Paragraph("SmartPay Guard - Transaction Detail", title_style),
        Paragraph(f"Personal transaction report · Generated {escape(datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'))}", body_style),
        Spacer(1, 10),
        Paragraph("Transaction summary", label_style),
        Spacer(1, 4),
        summary_table,
        Spacer(1, 10),
        Paragraph("Account and balance details", label_style),
        Spacer(1, 4),
        account_table,
        Spacer(1, 10),
        Paragraph("Risk signals", label_style),
        Spacer(1, 4),
        signal_table,
        Spacer(1, 10),
        Paragraph("Why this was flagged", label_style),
        Spacer(1, 4),
        Paragraph(reasons_text, body_style),
    ]
    if shap_contributions:
        story.extend([
            Spacer(1, 10),
            Paragraph("Feature-level risk contributions (SHAP)", label_style),
            Spacer(1, 4),
            ShapContributionChart(shap_contributions, document.width),
        ])
    if triggered_rules:
        rule_data = [[
            _cell("Rule", label_style),
            _cell("Result", label_style),
            _cell("Check details", label_style),
        ]]
        for rule in triggered_rules:
            rule_data.append([
                _cell(f"{rule.get('id', '-')} - {rule.get('name', '-')}", body_style),
                _cell("TRIGGERED" if rule.get("triggered") else "CLEAR", body_style),
                _cell(rule.get("detail"), body_style),
            ])
        rule_table = Table(rule_data, colWidths=(48 * mm, 26 * mm, 88 * mm), repeatRows=1)
        rule_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EFF4F7")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C7D2DC")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([
            Spacer(1, 10),
            Paragraph("Rule-based checks", label_style),
            Spacer(1, 4),
            rule_table,
        ])
    if network_graph.get("nodes"):
        story.extend([
            Spacer(1, 10),
            Paragraph("Transaction relationship graph", label_style),
            Spacer(1, 4),
            TransactionNetworkDiagram(network_graph, document.width),
        ])
    story.extend([
        Spacer(1, 10),
        Paragraph("Analyst note", label_style),
        Spacer(1, 4),
        Paragraph(escape(str(note)), body_style),
    ])
    if ai:
        ai_summary = ai.get("summary") or "-"
        ai_recommendation = ai.get("recommendation") or "-"
        story.extend([
            Spacer(1, 10),
            Paragraph("AI investigation brief", label_style),
            Spacer(1, 4),
            Paragraph(f"Recommendation: {escape(str(ai_recommendation))}", body_style),
            Spacer(1, 4),
            Paragraph(escape(str(ai_summary)), body_style),
        ])
        for title, key in (
            ("Key indicators", "key_indicators"),
            ("Recommended next steps", "next_steps"),
        ):
            items = ai.get(key) or []
            if items:
                story.extend([
                    Spacer(1, 5),
                    Paragraph(title, label_style),
                    Spacer(1, 3),
                    Paragraph("<br/>".join(f"- {escape(str(item))}" for item in items), body_style),
                ])
        resources = ai.get("reporting_resources") or []
        if resources:
            story.extend([
                Spacer(1, 5),
                Paragraph("Reporting resources", label_style),
                Spacer(1, 3),
                Paragraph(
                    "<br/>".join(
                        f"{escape(str(resource.get('label', '-')))}: "
                        f"{escape(str(resource.get('text', '-')))} "
                        f"({escape(str(resource.get('href', '-')))})"
                        for resource in resources
                    ),
                    body_style,
                ),
            ])

    document.build(story)
    return buffer.getvalue()
