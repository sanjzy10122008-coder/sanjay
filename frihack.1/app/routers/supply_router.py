from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["supply_chain"])

VALID_STATUSES = [
    "Order Placed",
    "Processing",
    "Dispatched",
    "In Transit",
    "Out for Delivery",
    "Delivered",
    "Delayed",
]


class SupplierCreateRequest(BaseModel):
    name: str = Field(..., min_length=2)
    contact_person: str
    email: str
    phone: str
    address: Optional[str] = ""
    products_supplied: Optional[str] = ""


class SupplierUpdateRequest(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    products_supplied: Optional[str] = None
    status: Optional[str] = None


class OrderCreateRequest(BaseModel):
    order_type: str = Field("supplier_inbound", pattern="^(supplier_inbound|customer_outbound)$")
    supplier_id: Optional[int] = None
    customer_id: Optional[int] = None
    counterparty_name: Optional[str] = None
    product_summary: str = Field(..., min_length=2)
    total_quantity: int = Field(..., gt=0)
    total_value: float = Field(0.0, ge=0)
    order_date: Optional[str] = None
    expected_delivery_date: str
    assigned_manager_name: str = "Delivery Manager"
    notes: Optional[str] = ""


class OrderStatusUpdateRequest(BaseModel):
    status: str
    notes: Optional[str] = ""
    delay_reason: Optional[str] = ""


class DeliveryConfirmRequest(BaseModel):
    confirmed_by_name: str = Field(..., min_length=2)
    confirmation_notes: str = Field(..., min_length=2)


@router.get("/suppliers")
def list_suppliers(user: Dict[str, Any] = Depends(require_permission("supply_chain:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        suppliers = rows_to_dicts(conn.execute("SELECT * FROM suppliers ORDER BY id ASC").fetchall())
        for s in suppliers:
            s["recent_purchases"] = rows_to_dicts(
                conn.execute(
                    """
                    SELECT pu.purchase_code, pu.quantity_ordered, pu.total_cost, pu.purchase_date, pu.status, p.name AS product_name
                    FROM purchases pu JOIN products p ON p.id = pu.product_id
                    WHERE pu.supplier_id = ? ORDER BY pu.id DESC LIMIT 5
                    """,
                    (s["id"],),
                ).fetchall()
            )
        return {"suppliers": suppliers}


@router.post("/suppliers")
def create_supplier(payload: SupplierCreateRequest, user: Dict[str, Any] = Depends(require_permission("supply_chain:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM suppliers").fetchone()["c"] + 1
        code = f"SUP-{cnt:04d}"
        cur = conn.execute(
            """
            INSERT INTO suppliers (
                supplier_code, name, contact_person, email, phone, address,
                products_supplied, on_time_rate, total_orders, delayed_orders, rating, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 100.0, 0, 0, 4.8, 'active', ?)
            """,
            (
                code, payload.name.strip(), payload.contact_person.strip(),
                payload.email.strip(), payload.phone.strip(), payload.address or "",
                payload.products_supplied or "", now_iso,
            ),
        )
        sid = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Registered supplier",
            entity_type="supplier",
            entity_id=str(sid),
            details=f"{code} - {payload.name}",
        )
        created = row_to_dict(conn.execute("SELECT * FROM suppliers WHERE id = ?", (sid,)).fetchone())
    event_bus.publish("supply_updated", {"supplier_id": sid})
    return {"supplier": created}


@router.put("/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, payload: SupplierUpdateRequest, user: Dict[str, Any] = Depends(require_permission("supply_chain:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Supplier not found")
        conn.execute(
            """
            UPDATE suppliers
            SET name = ?, contact_person = ?, email = ?, phone = ?, address = ?, products_supplied = ?, status = ?
            WHERE id = ?
            """,
            (
                payload.name or existing["name"],
                payload.contact_person or existing["contact_person"],
                payload.email or existing["email"],
                payload.phone or existing["phone"],
                payload.address if payload.address is not None else existing["address"],
                payload.products_supplied if payload.products_supplied is not None else existing["products_supplied"],
                payload.status or existing["status"],
                supplier_id,
            ),
        )
        updated = row_to_dict(conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone())
    event_bus.publish("supply_updated", {"supplier_id": supplier_id})
    return {"supplier": updated}


@router.get("/deliveries")
def get_deliveries_dashboard(user: Dict[str, Any] = Depends(require_permission("deliveries:read"))) -> Dict[str, Any]:
    today = datetime.now().date()
    today_str = today.isoformat()
    tomorrow_str = (today + timedelta(days=1)).isoformat()
    two_days_str = (today + timedelta(days=2)).isoformat()

    with db_session() as conn:
        run_operational_scan(conn)
        orders = rows_to_dicts(
            conn.execute("SELECT * FROM orders ORDER BY expected_delivery_date ASC, id DESC").fetchall()
        )
        for o in orders:
            o["history"] = rows_to_dicts(
                conn.execute("SELECT * FROM deliveries WHERE order_id = ? ORDER BY id DESC", (o["id"],)).fetchall()
            )
            try:
                exp = datetime.strptime(o["expected_delivery_date"][:10], "%Y-%m-%d").date()
                o["days_remaining"] = (exp - today).days
            except Exception:
                o["days_remaining"] = None

        suppliers = rows_to_dicts(conn.execute("SELECT * FROM suppliers ORDER BY on_time_rate ASC").fetchall())

        todays = [o for o in orders if o["expected_delivery_date"] == today_str and o["status"] != "Delivered"]
        tomorrows = [o for o in orders if o["expected_delivery_date"] == tomorrow_str and o["status"] != "Delivered"]
        due_within_2d = [
            o for o in orders
            if today_str <= o["expected_delivery_date"] <= two_days_str and o["status"] != "Delivered"
        ]
        pending = [o for o in orders if o["status"] not in ("Delivered", "Delayed")]
        completed = [o for o in orders if o["status"] == "Delivered"]
        delayed = [o for o in orders if o["status"] == "Delayed"]

        # Delivery trends across last 7 days or status counts
        status_counts = {st: 0 for st in VALID_STATUSES}
        for o in orders:
            status_counts[o["status"]] = status_counts.get(o["status"], 0) + 1

    return {
        "today": today_str,
        "tomorrow": tomorrow_str,
        "two_days_out": two_days_str,
        "summary": {
            "today_count": len(todays),
            "tomorrow_count": len(tomorrows),
            "within_two_days_count": len(due_within_2d),
            "pending_count": len(pending),
            "completed_count": len(completed),
            "delayed_count": len(delayed),
        },
        "buckets": {
            "today": todays,
            "tomorrow": tomorrows,
            "within_two_days": due_within_2d,
            "pending": pending,
            "completed": completed,
            "delayed": delayed,
        },
        "orders": orders,
        "suppliers": suppliers,
        "status_counts": status_counts,
    }


@router.post("/orders")
def create_order(payload: OrderCreateRequest, user: Dict[str, Any] = Depends(require_permission("deliveries:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        counterparty = payload.counterparty_name or ""
        if payload.supplier_id:
            sup = conn.execute("SELECT name FROM suppliers WHERE id = ?", (payload.supplier_id,)).fetchone()
            if sup:
                counterparty = sup["name"]
                conn.execute("UPDATE suppliers SET total_orders = total_orders + 1 WHERE id = ?", (payload.supplier_id,))
        elif payload.customer_id:
            cust = conn.execute("SELECT name FROM customers WHERE id = ?", (payload.customer_id,)).fetchone()
            if cust:
                counterparty = cust["name"]
        if not counterparty:
            raise HTTPException(status_code=400, detail="Supplier, customer, or counterparty name required")

        cnt = conn.execute("SELECT COUNT(*) AS c FROM orders").fetchone()["c"] + 1
        ocode = f"ORD-{datetime.now().year}-{cnt:04d}"
        cur = conn.execute(
            """
            INSERT INTO orders (
                order_code, order_type, supplier_id, customer_id, counterparty_name,
                product_summary, total_quantity, total_value, order_date, expected_delivery_date,
                actual_delivery_date, status, assigned_manager_id, assigned_manager_name,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'Order Placed', ?, ?, ?, ?, ?)
            """,
            (
                ocode, payload.order_type, payload.supplier_id, payload.customer_id, counterparty,
                payload.product_summary.strip(), payload.total_quantity, payload.total_value,
                payload.order_date or today_str, payload.expected_delivery_date,
                user["id"], payload.assigned_manager_name.strip(), payload.notes or "", now_iso, now_iso,
            ),
        )
        oid = cur.lastrowid
        conn.execute(
            """
            INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
            VALUES (?, 'status_update', 'Order Placed', ?, '', ?, ?)
            """,
            (oid, f"Order created with expected delivery {payload.expected_delivery_date}.", user["full_name"], now_iso),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Created shipment order",
            entity_type="order",
            entity_id=str(oid),
            details=f"{ocode} | {counterparty} | Expected: {payload.expected_delivery_date}",
        )
        run_operational_scan(conn)
        created = row_to_dict(conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone())
    event_bus.publish("deliveries_updated", {"order_id": oid})
    return {"order": created}


@router.put("/orders/{order_id}/status")
def update_order_status(order_id: int, payload: OrderStatusUpdateRequest, user: Dict[str, Any] = Depends(require_permission("deliveries:write"))) -> Dict[str, Any]:
    if payload.status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of {VALID_STATUSES}")
    if payload.status == "Delivered":
        raise HTTPException(
            status_code=400,
            detail="Orders cannot be marked Delivered without authorized delivery confirmation. Use confirm-delivery workflow.",
        )

    now_iso = utc_now_iso()
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Order not found")
        if existing["status"] == "Delivered":
            raise HTTPException(status_code=400, detail="Delivered orders cannot be reverted")

        conn.execute("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?", (payload.status, now_iso, order_id))
        ev_type = "delayed" if payload.status == "Delayed" else "status_update"
        msg = payload.notes.strip() if payload.notes else f"Status updated to {payload.status}"
        conn.execute(
            """
            INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (order_id, ev_type, payload.status, msg, payload.delay_reason or "", user["full_name"], now_iso),
        )
        if payload.status == "Delayed" and existing["supplier_id"] and existing["status"] != "Delayed":
            conn.execute(
                """
                UPDATE suppliers
                SET delayed_orders = delayed_orders + 1,
                    on_time_rate = CASE WHEN total_orders > 0 THEN ROUND(100.0 * (total_orders - (delayed_orders + 1)) / total_orders, 1) ELSE 100.0 END
                WHERE id = ?
                """,
                (existing["supplier_id"],),
            )

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated delivery status",
            entity_type="order",
            entity_id=str(order_id),
            details=f"{existing['order_code']}: {existing['status']} -> {payload.status}",
        )
        run_operational_scan(conn)
        updated = row_to_dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
    event_bus.publish("deliveries_updated", {"order_id": order_id})
    return {"order": updated}


@router.post("/orders/{order_id}/confirm-delivery")
def confirm_delivery(order_id: int, payload: DeliveryConfirmRequest, user: Dict[str, Any] = Depends(require_permission("deliveries:confirm"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Order not found")
        if existing["status"] == "Delivered":
            raise HTTPException(status_code=400, detail="Order is already confirmed delivered")

        conn.execute(
            """
            UPDATE orders
            SET status = 'Delivered', actual_delivery_date = ?, confirmed_by_name = ?,
                confirmed_at = ?, confirmation_notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (today_str, payload.confirmed_by_name.strip(), now_iso, payload.confirmation_notes.strip(), now_iso, order_id),
        )
        conn.execute(
            """
            INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
            VALUES (?, 'delivered', 'Delivered', ?, '', ?, ?)
            """,
            (order_id, f"Authorized delivery confirmation by {payload.confirmed_by_name.strip()}: {payload.confirmation_notes.strip()}", user["full_name"], now_iso),
        )
        if existing["supplier_id"]:
            sup = conn.execute("SELECT total_orders, delayed_orders FROM suppliers WHERE id = ?", (existing["supplier_id"],)).fetchone()
            if sup and sup["total_orders"] > 0:
                rate = round(100.0 * max(sup["total_orders"] - sup["delayed_orders"], 0) / sup["total_orders"], 1)
                conn.execute("UPDATE suppliers SET on_time_rate = ? WHERE id = ?", (rate, existing["supplier_id"]))

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Confirmed authorized delivery",
            entity_type="order",
            entity_id=str(order_id),
            details=f"{existing['order_code']} confirmed by {payload.confirmed_by_name}",
        )
        run_operational_scan(conn)
        updated = row_to_dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
    event_bus.publish("deliveries_updated", {"order_id": order_id, "status": "Delivered"})
    return {"order": updated}


@router.post("/deliveries/scan")
def trigger_delivery_scan(user: Dict[str, Any] = Depends(require_permission("deliveries:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        stats = run_operational_scan(conn)
    event_bus.publish("deliveries_updated", {"scan": True})
    return {"ok": True, "scan_stats": stats}
