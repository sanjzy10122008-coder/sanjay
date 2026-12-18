from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["sales"])


class SaleItemInput(BaseModel):
    product_id: int
    quantity: int = Field(..., gt=0)


class SaleCreateRequest(BaseModel):
    customer_id: Optional[int] = None
    customer_name: Optional[str] = "Walk-in Customer"
    items: List[SaleItemInput] = Field(..., min_length=1)
    discount_amount: float = Field(0.0, ge=0)
    payment_method: str = "Card"


@router.get("/sales")
def list_sales(user: Dict[str, Any] = Depends(require_permission("sales:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        sales = rows_to_dicts(conn.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 100").fetchall())
        for s in sales:
            s["items"] = rows_to_dicts(
                conn.execute("SELECT * FROM sale_items WHERE sale_id = ?", (s["id"],)).fetchall()
            )
        invoices = rows_to_dicts(conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 100").fetchall())
        return {"sales": sales, "invoices": invoices}


@router.get("/invoices/{invoice_number}")
def get_invoice(invoice_number: str, user: Dict[str, Any] = Depends(require_permission("sales:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        inv = row_to_dict(
            conn.execute("SELECT * FROM invoices WHERE invoice_number = ?", (invoice_number,)).fetchone()
        )
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        items = rows_to_dicts(conn.execute("SELECT * FROM sale_items WHERE sale_id = ?", (inv["sale_id"],)).fetchall())
        biz = row_to_dict(conn.execute("SELECT name, location, contact_email, contact_phone, registration_number, tax_id, currency FROM businesses ORDER BY id LIMIT 1").fetchone())
        return {"invoice": inv, "items": items, "business": biz}


@router.post("/sales")
def create_sale(payload: SaleCreateRequest, user: Dict[str, Any] = Depends(require_permission("sales:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        biz = conn.execute("SELECT tax_rate FROM businesses ORDER BY id LIMIT 1").fetchone()
        tax_rate = float(biz["tax_rate"]) if biz else 8.5

        branch_row = conn.execute("SELECT id FROM branches ORDER BY is_headquarters DESC, id ASC LIMIT 1").fetchone()
        branch_id = user.get("branch_id") or (branch_row["id"] if branch_row else 1)

        cust_name = payload.customer_name or "Walk-in Customer"
        if payload.customer_id:
            cust = conn.execute("SELECT id, name FROM customers WHERE id = ?", (payload.customer_id,)).fetchone()
            if not cust:
                raise HTTPException(status_code=404, detail="Selected customer not found")
            cust_name = cust["name"]

        # Aggregate quantities in case duplicate product_ids exist in payload
        merged_qty: Dict[int, int] = {}
        for item in payload.items:
            merged_qty[item.product_id] = merged_qty.get(item.product_id, 0) + item.quantity

        line_records = []
        subtotal = 0.0
        for pid, qty in merged_qty.items():
            row = conn.execute(
                """
                SELECT p.id, p.name, p.sku, p.unit_price, i.available_quantity, i.branch_id
                FROM products p
                JOIN inventory i ON i.product_id = p.id
                WHERE p.id = ?
                """,
                (pid,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"Product ID {pid} not found")
            if qty > row["available_quantity"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Insufficient stock for {row['name']} ({row['sku']}): requested {qty}, available {row['available_quantity']}",
                )
            line_total = round(qty * float(row["unit_price"]), 2)
            subtotal += line_total
            line_records.append({
                "product_id": pid,
                "name": row["name"],
                "sku": row["sku"],
                "quantity": qty,
                "unit_price": float(row["unit_price"]),
                "line_total": line_total,
                "prev_qty": row["available_quantity"],
                "branch_id": row["branch_id"],
            })

        subtotal = round(subtotal, 2)
        discount = min(round(payload.discount_amount, 2), subtotal)
        taxable = max(subtotal - discount, 0.0)
        tax_amount = round(taxable * (tax_rate / 100.0), 2)
        total_amount = round(taxable + tax_amount, 2)

        cnt = conn.execute("SELECT COUNT(*) AS c FROM sales").fetchone()["c"] + 1
        inv_num = f"INV-{datetime.now().year}-{cnt:05d}"
        while conn.execute("SELECT id FROM invoices WHERE invoice_number = ?", (inv_num,)).fetchone():
            cnt += 1
            inv_num = f"INV-{datetime.now().year}-{cnt:05d}"

        s_cur = conn.execute(
            """
            INSERT INTO sales (
                invoice_number, branch_id, customer_id, customer_name, subtotal,
                tax_amount, discount_amount, total_amount, payment_method, status,
                cashier_id, cashier_name, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'paid', ?, ?, ?)
            """,
            (
                inv_num, branch_id, payload.customer_id, cust_name, subtotal,
                tax_amount, discount, total_amount, payload.payment_method,
                user["id"], user["full_name"], now_iso,
            ),
        )
        sale_id = s_cur.lastrowid

        for lr in line_records:
            conn.execute(
                """
                INSERT INTO sale_items (sale_id, product_id, product_name, sku, quantity, unit_price, line_total)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sale_id, lr["product_id"], lr["name"], lr["sku"], lr["quantity"], lr["unit_price"], lr["line_total"]),
            )
            new_qty = lr["prev_qty"] - lr["quantity"]
            conn.execute(
                "UPDATE inventory SET available_quantity = ?, last_updated_at = ? WHERE product_id = ?",
                (new_qty, now_iso, lr["product_id"]),
            )
            conn.execute(
                """
                INSERT INTO inventory_transactions (
                    product_id, branch_id, previous_qty, delta_qty, updated_qty,
                    transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
                ) VALUES (?, ?, ?, ?, ?, 'sale', 'invoice', ?, ?, ?, ?, ?)
                """,
                (
                    lr["product_id"], lr["branch_id"], lr["prev_qty"], -lr["quantity"], new_qty,
                    inv_num, f"Sold on {inv_num} to {cust_name}",
                    user["id"], user["full_name"], now_iso,
                ),
            )

        conn.execute(
            """
            INSERT INTO invoices (
                invoice_number, sale_id, customer_id, customer_name, subtotal,
                tax_amount, discount_amount, total_amount, payment_method, payment_status,
                issued_at, issued_by_id, issued_by_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'paid', ?, ?, ?)
            """,
            (
                inv_num, sale_id, payload.customer_id, cust_name, subtotal,
                tax_amount, discount, total_amount, payload.payment_method,
                now_iso, user["id"], user["full_name"],
            ),
        )

        if payload.customer_id:
            conn.execute(
                "UPDATE customers SET total_spent = total_spent + ?, orders_count = orders_count + 1 WHERE id = ?",
                (total_amount, payload.customer_id),
            )
            conn.execute(
                """
                INSERT INTO customer_interactions (
                    customer_id, interaction_type, summary, outcome, follow_up_date, completed, user_id, user_name, created_at
                ) VALUES (?, 'purchase', ?, 'Completed', '', 1, ?, ?, ?)
                """,
                (payload.customer_id, f"Purchased {len(line_records)} item(s) via {inv_num} (${total_amount:,.2f})", user["id"], user["full_name"], now_iso),
            )

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Completed sale & issued invoice",
            entity_type="invoice",
            entity_id=inv_num,
            details=f"{inv_num} | {cust_name} | ${total_amount:,.2f} ({len(line_records)} SKUs deducted)",
        )
        run_operational_scan(conn)

        sale_row = row_to_dict(conn.execute("SELECT * FROM sales WHERE id = ?", (sale_id,)).fetchone())
        sale_row["items"] = rows_to_dicts(conn.execute("SELECT * FROM sale_items WHERE sale_id = ?", (sale_id,)).fetchall())
        inv_row = row_to_dict(conn.execute("SELECT * FROM invoices WHERE sale_id = ?", (sale_id,)).fetchone())

    event_bus.publish("sale_completed", {"invoice_number": inv_num, "total_amount": total_amount})
    event_bus.publish("inventory_updated", {"invoice_number": inv_num})
    return {"sale": sale_row, "invoice": inv_row}
