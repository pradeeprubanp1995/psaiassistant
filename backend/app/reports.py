import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta

from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .models import Order, StockItem


SALES_STATUSES = {"confirmed", "packed", "delivered"}


def build_report_payload(db, start: datetime, end: datetime) -> dict:
    orders = db.scalars(
        select(Order)
        .where(Order.created_at >= start, Order.created_at < end)
        .options(selectinload(Order.user), selectinload(Order.items))
        .order_by(Order.created_at)
    ).all()

    trend = {}
    cursor = start.date()
    while cursor < end.date():
        trend[cursor.isoformat()] = {"date": cursor.isoformat(), "revenue": 0, "orders": 0}
        cursor += timedelta(days=1)

    brand_sales = defaultdict(lambda: {"brand": "", "revenue": 0, "units": 0})
    customer_activity = defaultdict(
        lambda: {
            "user_id": 0,
            "customer": "",
            "orders": 0,
            "revenue": 0,
            "units": 0,
        }
    )
    status_counts = defaultdict(int)
    revenue = 0
    sold_units = 0
    sales_orders = 0

    for order in orders:
        status_counts[order.status] += 1
        customer = customer_activity[order.user.id]
        customer["user_id"] = order.user.id
        customer["customer"] = order.user.display_name or order.user.username
        customer["orders"] += 1

        if order.status not in SALES_STATUSES:
            continue
        order_revenue = sum(item.line_total for item in order.items)
        order_units = sum(item.quantity for item in order.items)
        revenue += order_revenue
        sold_units += order_units
        sales_orders += 1
        day = order.created_at.date().isoformat()
        if day not in trend:
            trend[day] = {"date": day, "revenue": 0, "orders": 0}
        trend[day]["revenue"] += order_revenue
        trend[day]["orders"] += 1
        customer["revenue"] += order_revenue
        customer["units"] += order_units

        for item in order.items:
            brand = brand_sales[item.brand]
            brand["brand"] = item.brand
            brand["revenue"] += item.line_total
            brand["units"] += item.quantity

    stock_items = db.scalars(select(StockItem)).all()
    stock_status = {"in_stock": 0, "low_stock": 0, "out_of_stock": 0}
    stock_cost_value = 0
    stock_retail_value = 0
    stock_in_hand = 0
    stock_available = 0
    for item in stock_items:
        available = item.in_hand_quantity - item.reserved_quantity
        if available <= 0:
            stock_status["out_of_stock"] += 1
        elif available <= item.reorder_level:
            stock_status["low_stock"] += 1
        else:
            stock_status["in_stock"] += 1
        stock_cost_value += item.cost_price * item.in_hand_quantity
        stock_retail_value += item.selling_price * item.in_hand_quantity
        stock_in_hand += item.in_hand_quantity
        stock_available += available

    return {
        "period": {
            "start": start.date().isoformat(),
            "end": (end.date() - timedelta(days=1)).isoformat(),
        },
        "summary": {
            "revenue": round(revenue, 2),
            "sales_orders": sales_orders,
            "total_orders": len(orders),
            "sold_units": sold_units,
            "average_order_value": round(revenue / sales_orders, 2) if sales_orders else 0,
            "average_selling_price": round(revenue / sold_units, 2) if sold_units else 0,
            "customers": len(customer_activity),
            "stock_in_hand": stock_in_hand,
            "stock_available": stock_available,
            "stock_cost_value": round(stock_cost_value, 2),
            "stock_retail_value": round(stock_retail_value, 2),
        },
        "sales_trend": sorted(trend.values(), key=lambda row: row["date"]),
        "brand_sales": sorted(
            brand_sales.values(),
            key=lambda row: row["revenue"],
            reverse=True,
        ),
        "order_status": [
            {"status": status, "count": status_counts.get(status, 0)}
            for status in ("pending", "confirmed", "rejected", "packed", "delivered", "cancelled")
        ],
        "stock_status": [
            {"status": status, "count": count}
            for status, count in stock_status.items()
        ],
        "customer_activity": sorted(
            customer_activity.values(),
            key=lambda row: row["revenue"],
            reverse=True,
        )[:10],
        "top_users": sorted(
            customer_activity.values(),
            key=lambda row: row["revenue"],
            reverse=True,
        )[:3],
    }


def _append_sheet(workbook, title: str, headers: list[str], rows: list[list]):
    sheet = workbook.create_sheet(title)
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    for column in sheet.columns:
        column_letter = column[0].column_letter
        sheet.column_dimensions[column_letter].width = min(
            max(len(str(cell.value or "")) for cell in column) + 2,
            36,
        )


def build_report_excel(payload: dict) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    _append_sheet(
        workbook,
        "Summary",
        ["Metric", "Value"],
        [[key, value] for key, value in payload["summary"].items()],
    )
    _append_sheet(
        workbook,
        "Sales Trend",
        ["Date", "Revenue", "Orders"],
        [[row["date"], row["revenue"], row["orders"]] for row in payload["sales_trend"]],
    )
    _append_sheet(
        workbook,
        "Brand Sales",
        ["Brand", "Revenue", "Units"],
        [[row["brand"], row["revenue"], row["units"]] for row in payload["brand_sales"]],
    )
    _append_sheet(
        workbook,
        "Order Status",
        ["Status", "Count"],
        [[row["status"], row["count"]] for row in payload["order_status"]],
    )
    _append_sheet(
        workbook,
        "Stock Status",
        ["Status", "Count"],
        [[row["status"], row["count"]] for row in payload["stock_status"]],
    )
    _append_sheet(
        workbook,
        "Customer Activity",
        ["Customer", "Orders", "Revenue", "Units"],
        [
            [row["customer"], row["orders"], row["revenue"], row["units"]]
            for row in payload["customer_activity"]
        ],
    )
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_report_csv(payload: dict) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ERP Report", payload["period"]["start"], payload["period"]["end"]])
    writer.writerow([])
    writer.writerow(["Summary"])
    writer.writerow(["Metric", "Value"])
    for key, value in payload["summary"].items():
        writer.writerow([key, value])
    writer.writerow([])
    writer.writerow(["Brand Sales"])
    writer.writerow(["Brand", "Revenue", "Units"])
    for row in payload["brand_sales"]:
        writer.writerow([row["brand"], row["revenue"], row["units"]])
    writer.writerow([])
    writer.writerow(["Order Status"])
    writer.writerow(["Status", "Count"])
    for row in payload["order_status"]:
        writer.writerow([row["status"], row["count"]])
    writer.writerow([])
    writer.writerow(["Customer Activity"])
    writer.writerow(["Customer", "Orders", "Revenue", "Units"])
    for row in payload["customer_activity"]:
        writer.writerow([row["customer"], row["orders"], row["revenue"], row["units"]])
    return output.getvalue().encode("utf-8-sig")


def build_report_pdf(payload: dict) -> bytes:
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, title="ERP Report")
    styles = getSampleStyleSheet()
    story = [
        Paragraph("ERP Performance Report", styles["Title"]),
        Paragraph(
            f"{payload['period']['start']} to {payload['period']['end']}",
            styles["Normal"],
        ),
        Spacer(1, 12),
        Paragraph("Summary", styles["Heading2"]),
    ]
    summary_rows = [["Metric", "Value"]] + [
        [key.replace("_", " ").title(), str(value)]
        for key, value in payload["summary"].items()
    ]
    story.append(_pdf_table(summary_rows))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Brand Sales", styles["Heading2"]))
    brand_rows = [["Brand", "Revenue", "Units"]] + [
        [row["brand"], str(row["revenue"]), str(row["units"])]
        for row in payload["brand_sales"]
    ]
    story.append(_pdf_table(brand_rows))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Order Status", styles["Heading2"]))
    status_rows = [["Status", "Count"]] + [
        [row["status"], str(row["count"])]
        for row in payload["order_status"]
    ]
    story.append(_pdf_table(status_rows))
    document.build(story)
    return output.getvalue()


def _pdf_table(rows: list[list[str]]) -> Table:
    table = Table(rows, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f6f4a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d5ddd3")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8faf7")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table
