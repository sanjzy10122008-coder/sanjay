from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.auth import require_permission
from app.database import db_session, log_activity, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import compute_operational_insights, run_operational_scan

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/notifications")
def list_notifications(
    category: str = "",
    priority: str = "",
    include_resolved: bool = False,
    user: Dict[str, Any] = Depends(require_permission("notifications:read")),
) -> Dict[str, Any]:
    with db_session() as conn:
        run_operational_scan(conn)
        q = "SELECT * FROM notifications WHERE 1=1"
        params = []
        if not include_resolved:
            q += " AND is_resolved = 0"
        if category.strip():
            q += " AND category = ?"
            params.append(category.strip())
        if priority.strip():
            q += " AND priority = ?"
            params.append(priority.strip())
        q += " ORDER BY is_resolved ASC, CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC"
        rows = rows_to_dicts(conn.execute(q, params).fetchall())
        unread = conn.execute("SELECT COUNT(*) AS c FROM notifications WHERE is_resolved = 0 AND is_read = 0").fetchone()["c"]
        unresolved = conn.execute("SELECT COUNT(*) AS c FROM notifications WHERE is_resolved = 0").fetchone()["c"]
        return {"notifications": rows, "unread_count": unread, "unresolved_count": unresolved}


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: int, user: Dict[str, Any] = Depends(require_permission("notifications:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notif_id,))
    event_bus.publish("notifications_updated", {"id": notif_id})
    return {"ok": True}


@router.post("/notifications/{notif_id}/resolve")
def resolve_notification(notif_id: int, user: Dict[str, Any] = Depends(require_permission("notifications:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM notifications WHERE id = ?", (notif_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Notification not found")
        conn.execute(
            "UPDATE notifications SET is_resolved = 1, is_read = 1, resolved_at = ? WHERE id = ?",
            (utc_now_iso(), notif_id),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Resolved notification",
            entity_type="notification",
            entity_id=str(notif_id),
            details=existing["title"],
        )
    event_bus.publish("notifications_updated", {"id": notif_id})
    return {"ok": True}


@router.get("/insights")
def get_insights(user: Dict[str, Any] = Depends(require_permission("insights:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        run_operational_scan(conn)
        insights = compute_operational_insights(conn)
        return {"insights": insights, "generated_at": utc_now_iso()}


@router.get("/analytics")
def get_analytics(
    period: str = "weekly",
    category: str = "",
    department: str = "",
    status_filter: str = "",
    start_date: str = "",
    end_date: str = "",
    user: Dict[str, Any] = Depends(require_permission("analytics:read")),
) -> Dict[str, Any]:
    today = datetime.now().date()
    if not start_date:
        days = 1 if period == "daily" else (7 if period == "weekly" else 30)
        start_date = (today - timedelta(days=days - 1)).isoformat()
    if not end_date:
        end_date = today.isoformat()

    with db_session() as conn:
        # 1. Sales by day
        sales_rows = rows_to_dicts(
            conn.execute(
                """
                SELECT substr(created_at, 1, 10) AS day,
                       ROUND(COALESCE(SUM(total_amount), 0), 2) AS revenue,
                       COUNT(*) AS invoice_count
                FROM sales
                WHERE substr(created_at, 1, 10) BETWEEN ? AND ?
                GROUP BY substr(created_at, 1, 10)
                ORDER BY day ASC
                """,
                (start_date, end_date),
            ).fetchall()
        )

        # 2. Purchase vs Sales comparison
        purchase_total = conn.execute(
            "SELECT ROUND(COALESCE(SUM(total_cost), 0), 2) AS t FROM purchases WHERE purchase_date BETWEEN ? AND ?",
            (start_date, end_date),
        ).fetchone()["t"]
        sales_total = conn.execute(
            "SELECT ROUND(COALESCE(SUM(total_amount), 0), 2) AS t FROM sales WHERE substr(created_at, 1, 10) BETWEEN ? AND ?",
            (start_date, end_date),
        ).fetchone()["t"]

        # 3. Product movement analysis (filtered by category if specified)
        pm_q = """
            SELECT p.id, p.sku, p.name, p.category, p.reorder_threshold, i.available_quantity,
                   COALESCE(SUM(CASE WHEN t.delta_qty > 0 THEN t.delta_qty ELSE 0 END), 0) AS units_in,
                   COALESCE(SUM(CASE WHEN t.delta_qty < 0 THEN ABS(t.delta_qty) ELSE 0 END), 0) AS units_out
            FROM products p
            JOIN inventory i ON i.product_id = p.id
            LEFT JOIN inventory_transactions t ON t.product_id = p.id AND substr(t.created_at, 1, 10) BETWEEN ? AND ?
            WHERE 1=1
        """
        pm_params = [start_date, end_date]
        if category.strip():
            pm_q += " AND p.category = ?"
            pm_params.append(category.strip())
        pm_q += " GROUP BY p.id ORDER BY units_out DESC"
        product_movement = rows_to_dicts(conn.execute(pm_q, pm_params).fetchall())

        # 4. Low-stock products
        low_stock = [p for p in product_movement if p["available_quantity"] <= p["reorder_threshold"]]

        # 5. Employee attendance report (filterable by department)
        att_q = """
            SELECT e.department,
                   COUNT(a.id) AS total_records,
                   SUM(CASE WHEN a.status = 'present' THEN 1 ELSE 0 END) AS on_time,
                   SUM(CASE WHEN a.status = 'late' THEN 1 ELSE 0 END) AS late,
                   SUM(CASE WHEN a.status = 'early_departure' THEN 1 ELSE 0 END) AS early_departure,
                   SUM(CASE WHEN a.status = 'emergency_exit' THEN 1 ELSE 0 END) AS emergency_exit,
                   ROUND(COALESCE(AVG(a.working_hours), 0), 2) AS avg_hours
            FROM employees e
            LEFT JOIN attendance a ON a.employee_id = e.id AND a.attendance_date BETWEEN ? AND ?
            WHERE e.employment_status = 'active'
        """
        att_params = [start_date, end_date]
        if department.strip():
            att_q += " AND e.department = ?"
            att_params.append(department.strip())
        att_q += " GROUP BY e.department ORDER BY e.department"
        attendance_summary = rows_to_dicts(conn.execute(att_q, att_params).fetchall())

        # 6. Customer activity
        customer_activity = rows_to_dicts(
            conn.execute(
                """
                SELECT id, customer_code, name, company, status, lead_stage, total_spent, orders_count, next_follow_up_at
                FROM customers
                ORDER BY total_spent DESC, orders_count DESC
                """
            ).fetchall()
        )

        # 7. Delivery & Supplier performance
        del_q = "SELECT status, COUNT(*) AS count FROM orders WHERE 1=1"
        del_params = []
        if status_filter.strip():
            del_q += " AND status = ?"
            del_params.append(status_filter.strip())
        del_q += " GROUP BY status"
        delivery_perf = rows_to_dicts(conn.execute(del_q, del_params).fetchall())

        supplier_perf = rows_to_dicts(
            conn.execute("SELECT supplier_code, name, total_orders, delayed_orders, on_time_rate, rating FROM suppliers ORDER BY on_time_rate DESC").fetchall()
        )

        categories = [r["category"] for r in conn.execute("SELECT DISTINCT category FROM products ORDER BY category").fetchall()]
        departments = [r["department"] for r in conn.execute("SELECT DISTINCT department FROM employees ORDER BY department").fetchall()]

    return {
        "filters": {
            "period": period,
            "start_date": start_date,
            "end_date": end_date,
            "category": category,
            "department": department,
            "status": status_filter,
        },
        "options": {"categories": categories, "departments": departments},
        "sales_series": sales_rows,
        "purchase_vs_sales": {"purchases": purchase_total, "sales": sales_total},
        "product_movement": product_movement,
        "low_stock": low_stock,
        "attendance_summary": attendance_summary,
        "customer_activity": customer_activity,
        "delivery_performance": delivery_perf,
        "supplier_performance": supplier_perf,
    }


@router.get("/reports/export")
def export_report_csv(
    report_type: str = "inventory",
    user: Dict[str, Any] = Depends(require_permission("reports:export")),
):
    with db_session() as conn:
        buf = io.StringIO()
        writer = csv.writer(buf)

        if report_type == "inventory":
            rows = conn.execute(
                """
                SELECT p.sku, p.name, p.category, p.unit, p.unit_price, p.cost_price,
                       i.available_quantity, p.reorder_threshold, i.damaged_quantity, i.last_updated_at
                FROM products p JOIN inventory i ON i.product_id = p.id ORDER BY p.sku
                """
            ).fetchall()
            writer.writerow(["SKU", "Product Name", "Category", "Unit", "Unit Price", "Cost Price", "Available Qty", "Reorder Threshold", "Damaged Qty", "Last Updated"])
            for r in rows:
                writer.writerow(list(r))
        elif report_type == "sales":
            rows = conn.execute(
                "SELECT invoice_number, customer_name, subtotal, tax_amount, discount_amount, total_amount, payment_method, cashier_name, created_at FROM sales ORDER BY id DESC"
            ).fetchall()
            writer.writerow(["Invoice", "Customer", "Subtotal", "Tax", "Discount", "Total", "Payment Method", "Cashier", "Issued At"])
            for r in rows:
                writer.writerow(list(r))
        elif report_type == "attendance":
            rows = conn.execute(
                """
                SELECT e.employee_code, e.full_name, e.department, a.attendance_date,
                       a.check_in_time, a.check_out_time, a.working_hours, a.status, a.verification_mode
                FROM attendance a JOIN employees e ON e.id = a.employee_id ORDER BY a.attendance_date DESC
                """
            ).fetchall()
            writer.writerow(["Employee ID", "Name", "Department", "Date", "Check In", "Check Out", "Working Hours", "Status", "Verification Mode"])
            for r in rows:
                writer.writerow(list(r))
        elif report_type == "deliveries":
            rows = conn.execute(
                "SELECT order_code, order_type, counterparty_name, product_summary, total_quantity, order_date, expected_delivery_date, actual_delivery_date, status, assigned_manager_name FROM orders ORDER BY expected_delivery_date"
            ).fetchall()
            writer.writerow(["Order ID", "Type", "Counterparty", "Products", "Qty", "Order Date", "Expected Delivery", "Actual Delivery", "Status", "Owner"])
            for r in rows:
                writer.writerow(list(r))
        elif report_type == "audit":
            rows = conn.execute(
                "SELECT id, user_name, role_name, action, entity_type, entity_id, details, created_at FROM activity_logs ORDER BY id DESC LIMIT 200"
            ).fetchall()
            writer.writerow(["Log ID", "User", "Role", "Action", "Entity Type", "Entity ID", "Details", "Timestamp"])
            for r in rows:
                writer.writerow(list(r))
        else:
            raise HTTPException(status_code=400, detail="Unsupported report type")

    filename = f"industryx_{report_type}_report_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/audit-logs")
def get_audit_logs(user: Dict[str, Any] = Depends(require_permission("reports:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        logs = rows_to_dicts(conn.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT 100").fetchall())
        return {"logs": logs}
