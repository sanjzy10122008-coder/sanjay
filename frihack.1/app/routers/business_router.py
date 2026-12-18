from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth import get_current_user, require_permission
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["business"])


class BusinessUpdateRequest(BaseModel):
    name: str
    logo_svg: Optional[str] = ""
    industry_type: str
    location: str
    contact_email: str
    contact_phone: str
    website: Optional[str] = ""
    operating_hours: Optional[str] = "Mon-Sat 09:00 - 18:00"
    operating_details: Optional[str] = ""
    registration_number: str
    tax_id: Optional[str] = ""
    currency: Optional[str] = "USD"
    tax_rate: Optional[float] = 8.5


class BranchCreateRequest(BaseModel):
    name: str
    code: str
    location: str
    phone: Optional[str] = ""
    manager_name: Optional[str] = ""
    is_headquarters: Optional[bool] = False


class BranchUpdateRequest(BaseModel):
    name: Optional[str] = None
    location: Optional[str] = None
    phone: Optional[str] = None
    manager_name: Optional[str] = None
    status: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    settings: Dict[str, str]


@router.get("/business")
def get_business(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with db_session() as conn:
        biz = row_to_dict(conn.execute("SELECT * FROM businesses ORDER BY id LIMIT 1").fetchone())
        branches = rows_to_dicts(conn.execute("SELECT * FROM branches ORDER BY is_headquarters DESC, id ASC").fetchall())
        return {"business": biz, "branches": branches}


@router.put("/business")
def update_business(payload: BusinessUpdateRequest, user: Dict[str, Any] = Depends(require_permission("business:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        biz = conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()
        if not biz:
            cur = conn.execute(
                """
                INSERT INTO businesses (
                    name, logo_svg, industry_type, location, contact_email, contact_phone,
                    website, operating_hours, operating_details, registration_number,
                    tax_id, currency, tax_rate, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.name, payload.logo_svg or "", payload.industry_type, payload.location,
                    payload.contact_email, payload.contact_phone, payload.website or "",
                    payload.operating_hours or "", payload.operating_details or "",
                    payload.registration_number, payload.tax_id or "",
                    payload.currency or "USD", payload.tax_rate or 8.5, now_iso, now_iso,
                ),
            )
            biz_id = cur.lastrowid
        else:
            biz_id = biz["id"]
            conn.execute(
                """
                UPDATE businesses
                SET name = ?, logo_svg = ?, industry_type = ?, location = ?, contact_email = ?,
                    contact_phone = ?, website = ?, operating_hours = ?, operating_details = ?,
                    registration_number = ?, tax_id = ?, currency = ?, tax_rate = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    payload.name, payload.logo_svg or "", payload.industry_type, payload.location,
                    payload.contact_email, payload.contact_phone, payload.website or "",
                    payload.operating_hours or "", payload.operating_details or "",
                    payload.registration_number, payload.tax_id or "",
                    payload.currency or "USD", payload.tax_rate or 8.5, now_iso, biz_id,
                ),
            )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated business profile",
            entity_type="business",
            entity_id=str(biz_id),
            details=payload.name,
        )
        updated = row_to_dict(conn.execute("SELECT * FROM businesses WHERE id = ?", (biz_id,)).fetchone())
    event_bus.publish("business_updated", {"business_id": biz_id})
    return {"business": updated}


@router.post("/branches")
def create_branch(payload: BranchCreateRequest, user: Dict[str, Any] = Depends(require_permission("business:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        biz = conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()
        if not biz:
            raise HTTPException(status_code=400, detail="Register business first")
        dup = conn.execute("SELECT id FROM branches WHERE upper(code) = upper(?)", (payload.code.strip(),)).fetchone()
        if dup:
            raise HTTPException(status_code=400, detail="Branch code already exists")
        cur = conn.execute(
            """
            INSERT INTO branches (business_id, name, code, location, phone, manager_name, is_headquarters, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                biz["id"], payload.name.strip(), payload.code.strip().upper(),
                payload.location.strip(), payload.phone or "", payload.manager_name or "",
                1 if payload.is_headquarters else 0, utc_now_iso(),
            ),
        )
        bid = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Added business branch",
            entity_type="branch",
            entity_id=str(bid),
            details=f"{payload.name} ({payload.code.upper()})",
        )
        branch = row_to_dict(conn.execute("SELECT * FROM branches WHERE id = ?", (bid,)).fetchone())
    event_bus.publish("business_updated", {"branch_id": bid})
    return {"branch": branch}


@router.put("/branches/{branch_id}")
def update_branch(branch_id: int, payload: BranchUpdateRequest, user: Dict[str, Any] = Depends(require_permission("business:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM branches WHERE id = ?", (branch_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Branch not found")
        conn.execute(
            """
            UPDATE branches SET name = ?, location = ?, phone = ?, manager_name = ?, status = ?
            WHERE id = ?
            """,
            (
                payload.name or existing["name"],
                payload.location or existing["location"],
                payload.phone if payload.phone is not None else existing["phone"],
                payload.manager_name if payload.manager_name is not None else existing["manager_name"],
                payload.status if payload.status in ("active", "inactive") else existing["status"],
                branch_id,
            ),
        )
        branch = row_to_dict(conn.execute("SELECT * FROM branches WHERE id = ?", (branch_id,)).fetchone())
    event_bus.publish("business_updated", {"branch_id": branch_id})
    return {"branch": branch}


@router.get("/settings")
def get_settings(user: Dict[str, Any] = Depends(require_permission("settings:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute("SELECT key, value, updated_at FROM system_settings ORDER BY key").fetchall()
        return {"settings": {r["key"]: r["value"] for r in rows}, "records": rows_to_dicts(rows)}


@router.put("/settings")
def update_settings(payload: SettingsUpdateRequest, user: Dict[str, Any] = Depends(require_permission("settings:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        for k, v in payload.settings.items():
            conn.execute(
                """
                INSERT INTO system_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (k, str(v), now_iso),
            )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated system settings",
            entity_type="settings",
            details=", ".join(payload.settings.keys()),
        )
        rows = conn.execute("SELECT key, value FROM system_settings").fetchall()
    event_bus.publish("settings_updated", {})
    return {"settings": {r["key"]: r["value"] for r in rows}}


@router.get("/dashboard/overview")
def get_overview(user: Dict[str, Any] = Depends(require_permission("overview:read"))) -> Dict[str, Any]:
    today = datetime.now().date()
    today_str = today.isoformat()
    in_two_days_str = (today + timedelta(days=2)).isoformat()
    seven_days_ago = (today - timedelta(days=6)).isoformat()

    with db_session() as conn:
        run_operational_scan(conn)

        total_products = conn.execute("SELECT COUNT(*) AS c FROM products WHERE status = 'active'").fetchone()["c"]
        total_stock = conn.execute("SELECT COALESCE(SUM(available_quantity), 0) AS s FROM inventory").fetchone()["s"]
        low_stock_count = conn.execute(
            """
            SELECT COUNT(*) AS c
            FROM products p JOIN inventory i ON i.product_id = p.id
            WHERE p.status = 'active' AND i.available_quantity <= p.reorder_threshold
            """
        ).fetchone()["c"]

        today_sales_row = conn.execute(
            "SELECT COALESCE(SUM(total_amount), 0.0) AS total, COUNT(*) AS cnt FROM sales WHERE substr(created_at, 1, 10) = ?",
            (today_str,),
        ).fetchone()

        total_customers = conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"]
        pending_followups = conn.execute(
            "SELECT COUNT(*) AS c FROM customers WHERE next_follow_up_at != '' AND next_follow_up_at <= ? AND status != 'inactive'",
            (today_str,),
        ).fetchone()["c"]

        total_employees = conn.execute("SELECT COUNT(*) AS c FROM employees WHERE employment_status = 'active'").fetchone()["c"]
        present_employees = conn.execute(
            "SELECT COUNT(*) AS c FROM attendance WHERE attendance_date = ? AND check_in_time != ''",
            (today_str,),
        ).fetchone()["c"]
        absent_employees = max(total_employees - present_employees, 0)

        upcoming_deliveries = conn.execute(
            """
            SELECT COUNT(*) AS c FROM orders
            WHERE status != 'Delivered' AND expected_delivery_date >= ? AND expected_delivery_date <= ?
            """,
            (today_str, in_two_days_str),
        ).fetchone()["c"]
        pending_orders = conn.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE status NOT IN ('Delivered', 'Delayed')"
        ).fetchone()["c"]
        delayed_shipments = conn.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE status = 'Delayed'"
        ).fetchone()["c"]

        # Chart 1: Sales last 7 days
        sales_series_raw = conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COALESCE(SUM(total_amount), 0.0) AS revenue, COUNT(*) AS orders
            FROM sales
            WHERE substr(created_at, 1, 10) >= ?
            GROUP BY substr(created_at, 1, 10)
            ORDER BY day ASC
            """,
            (seven_days_ago,),
        ).fetchall()
        sales_map = {r["day"]: dict(r) for r in sales_series_raw}
        sales_chart = []
        for i in range(6, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            entry = sales_map.get(d, {"day": d, "revenue": 0.0, "orders": 0})
            sales_chart.append({"label": d[5:], "date": d, "revenue": round(float(entry["revenue"]), 2), "orders": entry["orders"]})

        # Chart 2: Inventory movement last 7 days (inbound vs outbound)
        inv_raw = conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day,
                   COALESCE(SUM(CASE WHEN delta_qty > 0 THEN delta_qty ELSE 0 END), 0) AS inbound,
                   COALESCE(SUM(CASE WHEN delta_qty < 0 THEN ABS(delta_qty) ELSE 0 END), 0) AS outbound
            FROM inventory_transactions
            WHERE substr(created_at, 1, 10) >= ?
            GROUP BY substr(created_at, 1, 10)
            ORDER BY day ASC
            """,
            (seven_days_ago,),
        ).fetchall()
        inv_map = {r["day"]: dict(r) for r in inv_raw}
        inventory_chart = []
        for i in range(6, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            entry = inv_map.get(d, {"inbound": 0, "outbound": 0})
            inventory_chart.append({"label": d[5:], "date": d, "inbound": entry["inbound"], "outbound": entry["outbound"]})

        # Chart 3: Attendance breakdown today
        att_breakdown = rows_to_dicts(
            conn.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM attendance WHERE attendance_date = ?
                GROUP BY status
                """,
                (today_str,),
            ).fetchall()
        )
        att_counts = {r["status"]: r["count"] for r in att_breakdown}
        attendance_chart = [
            {"label": "Present (On Time)", "value": att_counts.get("present", 0), "color": "#0d9488"},
            {"label": "Late", "value": att_counts.get("late", 0), "color": "#f59e0b"},
            {"label": "Emergency Exit", "value": att_counts.get("emergency_exit", 0), "color": "#6366f1"},
            {"label": "Absent", "value": absent_employees, "color": "#ef4444"},
        ]

        # Chart 4: Delivery status breakdown
        del_breakdown = rows_to_dicts(
            conn.execute("SELECT status, COUNT(*) AS count FROM orders GROUP BY status").fetchall()
        )

        recent_activities = rows_to_dicts(
            conn.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT 12").fetchall()
        )
        important_notifications = rows_to_dicts(
            conn.execute(
                """
                SELECT * FROM notifications
                WHERE is_resolved = 0
                ORDER BY CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC
                LIMIT 10
                """
            ).fetchall()
        )
        upcoming_orders_list = rows_to_dicts(
            conn.execute(
                """
                SELECT * FROM orders
                WHERE status != 'Delivered'
                ORDER BY expected_delivery_date ASC
                LIMIT 6
                """
            ).fetchall()
        )
        biz = row_to_dict(conn.execute("SELECT name, currency, industry_type FROM businesses ORDER BY id LIMIT 1").fetchone())

    return {
        "last_updated": utc_now_iso(),
        "business": biz,
        "kpis": {
            "total_products": total_products,
            "total_available_stock": total_stock,
            "low_stock_products": low_stock_count,
            "today_sales": round(float(today_sales_row["total"]), 2),
            "today_sales_count": today_sales_row["cnt"],
            "total_customers": total_customers,
            "pending_followups": pending_followups,
            "total_employees": total_employees,
            "employees_present": present_employees,
            "employees_absent": absent_employees,
            "upcoming_deliveries": upcoming_deliveries,
            "pending_orders": pending_orders,
            "delayed_shipments": delayed_shipments,
        },
        "charts": {
            "sales": sales_chart,
            "inventory_movement": inventory_chart,
            "attendance": attendance_chart,
            "delivery_status": del_breakdown,
        },
        "recent_activities": recent_activities,
        "notifications": important_notifications,
        "upcoming_orders": upcoming_orders_list,
    }
