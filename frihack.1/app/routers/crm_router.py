from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["customers"])


class CustomerCreateRequest(BaseModel):
    name: str = Field(..., min_length=2)
    email: Optional[str] = ""
    phone: str = Field(..., min_length=3)
    company: Optional[str] = ""
    address: Optional[str] = ""
    status: str = "active"
    lead_stage: str = "new"
    next_follow_up_at: Optional[str] = ""
    follow_up_notes: Optional[str] = ""


class CustomerUpdateRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    address: Optional[str] = None
    status: Optional[str] = None
    lead_stage: Optional[str] = None
    next_follow_up_at: Optional[str] = None
    follow_up_notes: Optional[str] = None


class InteractionCreateRequest(BaseModel):
    interaction_type: str = Field(..., pattern="^(enquiry|call|email|meeting|follow_up)$")
    summary: str = Field(..., min_length=2)
    outcome: Optional[str] = ""
    follow_up_date: Optional[str] = ""
    completed: bool = True
    clear_customer_followup: bool = False


@router.get("/customers")
def list_customers(
    search: str = "",
    status_filter: str = "",
    user: Dict[str, Any] = Depends(require_permission("customers:read")),
) -> Dict[str, Any]:
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        q = "SELECT * FROM customers WHERE 1=1"
        params = []
        if search.strip():
            like = f"%{search.strip()}%"
            q += " AND (name LIKE ? OR customer_code LIKE ? OR company LIKE ? OR email LIKE ? OR phone LIKE ?)"
            params.extend([like, like, like, like, like])
        if status_filter.strip():
            q += " AND status = ?"
            params.append(status_filter.strip())
        q += " ORDER BY id DESC"

        customers = rows_to_dicts(conn.execute(q, params).fetchall())
        for c in customers:
            fu = c["next_follow_up_at"] or ""
            c["is_followup_overdue"] = bool(fu and fu < today_str and c["status"] != "inactive")
            c["is_followup_due_soon"] = bool(fu and fu == today_str and c["status"] != "inactive")

        interactions = rows_to_dicts(
            conn.execute(
                """
                SELECT ci.*, c.name AS customer_name, c.customer_code
                FROM customer_interactions ci
                JOIN customers c ON c.id = ci.customer_id
                ORDER BY ci.id DESC LIMIT 60
                """
            ).fetchall()
        )
        return {"customers": customers, "interactions": interactions}


@router.get("/customers/{customer_id}")
def get_customer_detail(customer_id: int, user: Dict[str, Any] = Depends(require_permission("customers:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        cust = row_to_dict(conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone())
        if not cust:
            raise HTTPException(status_code=404, detail="Customer not found")
        interactions = rows_to_dicts(
            conn.execute("SELECT * FROM customer_interactions WHERE customer_id = ? ORDER BY id DESC", (customer_id,)).fetchall()
        )
        purchases = rows_to_dicts(
            conn.execute("SELECT * FROM sales WHERE customer_id = ? ORDER BY id DESC", (customer_id,)).fetchall()
        )
        return {"customer": cust, "interactions": interactions, "purchases": purchases}


@router.post("/customers")
def create_customer(payload: CustomerCreateRequest, user: Dict[str, Any] = Depends(require_permission("customers:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"] + 1
        code = f"CUST-{cnt:04d}"
        cur = conn.execute(
            """
            INSERT INTO customers (
                customer_code, name, email, phone, company, address, status, lead_stage,
                next_follow_up_at, follow_up_notes, assigned_user_id, total_spent, orders_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 0, ?)
            """,
            (
                code, payload.name.strip(), payload.email or "", payload.phone.strip(),
                payload.company or "", payload.address or "", payload.status,
                payload.lead_stage, payload.next_follow_up_at or "", payload.follow_up_notes or "",
                user["id"], now_iso,
            ),
        )
        cid = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Registered customer",
            entity_type="customer",
            entity_id=str(cid),
            details=f"{code} - {payload.name}",
        )
        run_operational_scan(conn)
        created = row_to_dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    event_bus.publish("customers_updated", {"customer_id": cid})
    return {"customer": created}


@router.put("/customers/{customer_id}")
def update_customer(customer_id: int, payload: CustomerUpdateRequest, user: Dict[str, Any] = Depends(require_permission("customers:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Customer not found")
        conn.execute(
            """
            UPDATE customers
            SET name = ?, email = ?, phone = ?, company = ?, address = ?,
                status = ?, lead_stage = ?, next_follow_up_at = ?, follow_up_notes = ?
            WHERE id = ?
            """,
            (
                payload.name.strip() if payload.name else existing["name"],
                payload.email if payload.email is not None else existing["email"],
                payload.phone.strip() if payload.phone else existing["phone"],
                payload.company if payload.company is not None else existing["company"],
                payload.address if payload.address is not None else existing["address"],
                payload.status or existing["status"],
                payload.lead_stage or existing["lead_stage"],
                payload.next_follow_up_at if payload.next_follow_up_at is not None else existing["next_follow_up_at"],
                payload.follow_up_notes if payload.follow_up_notes is not None else existing["follow_up_notes"],
                customer_id,
            ),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated customer / follow-up",
            entity_type="customer",
            entity_id=str(customer_id),
            details=payload.name or existing["name"],
        )
        run_operational_scan(conn)
        updated = row_to_dict(conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone())
    event_bus.publish("customers_updated", {"customer_id": customer_id})
    return {"customer": updated}


@router.post("/customers/{customer_id}/interactions")
def add_interaction(customer_id: int, payload: InteractionCreateRequest, user: Dict[str, Any] = Depends(require_permission("customers:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        cust = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not cust:
            raise HTTPException(status_code=404, detail="Customer not found")

        cur = conn.execute(
            """
            INSERT INTO customer_interactions (
                customer_id, interaction_type, summary, outcome, follow_up_date, completed, user_id, user_name, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id, payload.interaction_type, payload.summary.strip(),
                payload.outcome or "", payload.follow_up_date or "",
                1 if payload.completed else 0, user["id"], user["full_name"], now_iso,
            ),
        )
        iid = cur.lastrowid

        if payload.follow_up_date:
            conn.execute(
                "UPDATE customers SET next_follow_up_at = ?, follow_up_notes = ? WHERE id = ?",
                (payload.follow_up_date, payload.summary.strip(), customer_id),
            )
        elif payload.clear_customer_followup:
            conn.execute(
                "UPDATE customers SET next_follow_up_at = '', follow_up_notes = '' WHERE id = ?",
                (customer_id,),
            )

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action=f"Logged customer {payload.interaction_type}",
            entity_type="customer",
            entity_id=str(customer_id),
            details=f"{cust['name']}: {payload.summary.strip()}",
        )
        run_operational_scan(conn)
        created = row_to_dict(conn.execute("SELECT * FROM customer_interactions WHERE id = ?", (iid,)).fetchone())
    event_bus.publish("customers_updated", {"customer_id": customer_id})
    return {"interaction": created}


@router.post("/interactions/{interaction_id}/complete")
def complete_interaction(interaction_id: int, user: Dict[str, Any] = Depends(require_permission("customers:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM customer_interactions WHERE id = ?", (interaction_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Interaction not found")
        conn.execute("UPDATE customer_interactions SET completed = 1, outcome = COALESCE(NULLIF(outcome, ''), 'Resolved') WHERE id = ?", (interaction_id,))
        run_operational_scan(conn)
    event_bus.publish("customers_updated", {"interaction_id": interaction_id})
    return {"ok": True}
