from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["inventory"])


class ProductCreateRequest(BaseModel):
    sku: str = Field(..., min_length=2)
    name: str = Field(..., min_length=2)
    category: str
    unit: str = "pcs"
    unit_price: float = Field(..., gt=0)
    cost_price: float = Field(..., ge=0)
    reorder_threshold: int = Field(15, ge=0)
    initial_stock: int = Field(0, ge=0)
    supplier_id: Optional[int] = None
    description: Optional[str] = ""


class ProductUpdateRequest(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    cost_price: Optional[float] = None
    reorder_threshold: Optional[int] = None
    supplier_id: Optional[int] = None
    description: Optional[str] = None
    status: Optional[str] = None


class StockAdjustmentRequest(BaseModel):
    product_id: int
    transaction_type: str = Field(..., pattern="^(return|damage|adjustment)$")
    quantity_delta: int
    notes: str = Field(..., min_length=2)


class PurchaseCreateRequest(BaseModel):
    supplier_id: int
    product_id: int
    quantity_ordered: int = Field(..., gt=0)
    unit_cost: float = Field(..., ge=0)
    purchase_date: Optional[str] = None
    expected_date: Optional[str] = ""
    receive_immediately: bool = False
    notes: Optional[str] = ""


class PurchaseReceiveRequest(BaseModel):
    quantity_received: Optional[int] = None
    notes: Optional[str] = ""


def _default_branch_id(conn) -> int:
    row = conn.execute("SELECT id FROM branches ORDER BY is_headquarters DESC, id ASC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="No branch configured")
    return row["id"]


@router.get("/inventory")
def list_inventory(
    search: str = "",
    category: str = "",
    low_stock_only: bool = False,
    user: Dict[str, Any] = Depends(require_permission("inventory:read")),
) -> Dict[str, Any]:
    with db_session() as conn:
        query = """
            SELECT p.*, i.id AS inventory_id, i.branch_id, i.available_quantity,
                   i.reserved_quantity, i.damaged_quantity, i.last_updated_at,
                   s.name AS supplier_name, s.supplier_code,
                   b.name AS branch_name
            FROM products p
            JOIN inventory i ON i.product_id = p.id
            LEFT JOIN suppliers s ON s.id = p.supplier_id
            LEFT JOIN branches b ON b.id = i.branch_id
            WHERE 1=1
        """
        params = []
        if search.strip():
            like = f"%{search.strip()}%"
            query += " AND (p.name LIKE ? OR p.sku LIKE ? OR p.category LIKE ?)"
            params.extend([like, like, like])
        if category.strip():
            query += " AND p.category = ?"
            params.append(category.strip())
        if low_stock_only:
            query += " AND i.available_quantity <= p.reorder_threshold"
        query += " ORDER BY p.id DESC"

        products = rows_to_dicts(conn.execute(query, params).fetchall())
        for p in products:
            qty = p["available_quantity"]
            thresh = p["reorder_threshold"]
            p["is_low_stock"] = qty <= thresh
            p["is_depleted"] = qty == 0
            p["required_replenishment"] = max((thresh * 2) - qty, thresh) if qty <= thresh else 0

        categories = [
            r["category"]
            for r in conn.execute("SELECT DISTINCT category FROM products ORDER BY category").fetchall()
        ]
        transactions = rows_to_dicts(
            conn.execute(
                """
                SELECT t.*, p.name AS product_name, p.sku
                FROM inventory_transactions t
                JOIN products p ON p.id = t.product_id
                ORDER BY t.id DESC LIMIT 60
                """
            ).fetchall()
        )
        return {"products": products, "categories": categories, "transactions": transactions}


@router.post("/products")
def create_product(payload: ProductCreateRequest, user: Dict[str, Any] = Depends(require_permission("inventory:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        dup = conn.execute("SELECT id FROM products WHERE upper(sku) = upper(?)", (payload.sku.strip(),)).fetchone()
        if dup:
            raise HTTPException(status_code=400, detail=f"SKU {payload.sku.strip().upper()} already exists")

        biz = conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()
        biz_id = biz["id"] if biz else None
        branch_id = user.get("branch_id") or _default_branch_id(conn)

        cur = conn.execute(
            """
            INSERT INTO products (
                business_id, sku, name, category, unit, unit_price, cost_price,
                reorder_threshold, supplier_id, description, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                biz_id, payload.sku.strip().upper(), payload.name.strip(), payload.category.strip(),
                payload.unit.strip(), payload.unit_price, payload.cost_price,
                payload.reorder_threshold, payload.supplier_id, payload.description or "", now_iso,
            ),
        )
        pid = cur.lastrowid
        conn.execute(
            """
            INSERT INTO inventory (product_id, branch_id, available_quantity, reserved_quantity, damaged_quantity, last_updated_at)
            VALUES (?, ?, ?, 0, 0, ?)
            """,
            (pid, branch_id, payload.initial_stock, now_iso),
        )
        if payload.initial_stock > 0:
            conn.execute(
                """
                INSERT INTO inventory_transactions (
                    product_id, branch_id, previous_qty, delta_qty, updated_qty,
                    transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
                ) VALUES (?, ?, 0, ?, ?, 'initial', 'product', ?, 'Initial opening stock', ?, ?, ?)
                """,
                (pid, branch_id, payload.initial_stock, payload.initial_stock, str(pid), user["id"], user["full_name"], now_iso),
            )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Added product to catalog",
            entity_type="product",
            entity_id=str(pid),
            details=f"{payload.sku.upper()} - {payload.name} (opening stock: {payload.initial_stock})",
        )
        run_operational_scan(conn)
        created = row_to_dict(
            conn.execute(
                "SELECT p.*, i.available_quantity FROM products p JOIN inventory i ON i.product_id = p.id WHERE p.id = ?",
                (pid,),
            ).fetchone()
        )
    event_bus.publish("inventory_updated", {"product_id": pid})
    return {"product": created}


@router.put("/products/{product_id}")
def update_product(product_id: int, payload: ProductUpdateRequest, user: Dict[str, Any] = Depends(require_permission("inventory:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Product not found")
        conn.execute(
            """
            UPDATE products
            SET name = ?, category = ?, unit = ?, unit_price = ?, cost_price = ?,
                reorder_threshold = ?, supplier_id = ?, description = ?, status = ?
            WHERE id = ?
            """,
            (
                payload.name.strip() if payload.name else existing["name"],
                payload.category.strip() if payload.category else existing["category"],
                payload.unit.strip() if payload.unit else existing["unit"],
                payload.unit_price if payload.unit_price is not None else existing["unit_price"],
                payload.cost_price if payload.cost_price is not None else existing["cost_price"],
                payload.reorder_threshold if payload.reorder_threshold is not None else existing["reorder_threshold"],
                payload.supplier_id if payload.supplier_id is not None else existing["supplier_id"],
                payload.description if payload.description is not None else existing["description"],
                payload.status if payload.status in ("active", "archived") else existing["status"],
                product_id,
            ),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated product details",
            entity_type="product",
            entity_id=str(product_id),
            details=payload.name or existing["name"],
        )
        run_operational_scan(conn)
        updated = row_to_dict(conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone())
    event_bus.publish("inventory_updated", {"product_id": product_id})
    return {"product": updated}


@router.post("/inventory/adjust")
def adjust_inventory(payload: StockAdjustmentRequest, user: Dict[str, Any] = Depends(require_permission("inventory:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    if payload.quantity_delta == 0:
        raise HTTPException(status_code=400, detail="Quantity delta cannot be zero")

    with db_session() as conn:
        inv = conn.execute(
            """
            SELECT i.*, p.name AS product_name, p.sku
            FROM inventory i
            JOIN products p ON p.id = i.product_id
            WHERE i.product_id = ?
            """,
            (payload.product_id,),
        ).fetchone()
        if not inv:
            raise HTTPException(status_code=404, detail="Inventory record not found")

        prev_qty = inv["available_quantity"]
        delta = payload.quantity_delta
        if payload.transaction_type == "damage" and delta > 0:
            delta = -delta
        elif payload.transaction_type == "return" and delta < 0:
            delta = abs(delta)

        new_qty = prev_qty + delta
        if new_qty < 0:
            raise HTTPException(status_code=400, detail=f"Cannot reduce stock below 0 (available: {prev_qty})")

        damaged_qty = inv["damaged_quantity"] + (abs(delta) if payload.transaction_type == "damage" else 0)
        conn.execute(
            "UPDATE inventory SET available_quantity = ?, damaged_quantity = ?, last_updated_at = ? WHERE product_id = ?",
            (new_qty, damaged_qty, now_iso, payload.product_id),
        )
        conn.execute(
            """
            INSERT INTO inventory_transactions (
                product_id, branch_id, previous_qty, delta_qty, updated_qty,
                transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?)
            """,
            (
                payload.product_id, inv["branch_id"], prev_qty, delta, new_qty,
                payload.transaction_type, str(payload.product_id), payload.notes.strip(),
                user["id"], user["full_name"], now_iso,
            ),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action=f"Inventory {payload.transaction_type}",
            entity_type="inventory",
            entity_id=str(payload.product_id),
            details=f"{inv['sku']}: {prev_qty} -> {new_qty} ({delta:+d}) | {payload.notes}",
        )
        run_operational_scan(conn)
    event_bus.publish("inventory_updated", {"product_id": payload.product_id})
    return {"ok": True, "previous_qty": prev_qty, "delta_qty": delta, "updated_qty": new_qty}


@router.get("/purchases")
def list_purchases(user: Dict[str, Any] = Depends(require_permission("purchases:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        rows = rows_to_dicts(
            conn.execute(
                """
                SELECT pu.*, p.name AS product_name, p.sku, p.category,
                       i.available_quantity, p.reorder_threshold,
                       s.name AS supplier_name, s.supplier_code
                FROM purchases pu
                JOIN products p ON p.id = pu.product_id
                JOIN inventory i ON i.product_id = p.id
                JOIN suppliers s ON s.id = pu.supplier_id
                ORDER BY pu.id DESC
                """
            ).fetchall()
        )
        return {"purchases": rows}


@router.post("/purchases")
def create_purchase(payload: PurchaseCreateRequest, user: Dict[str, Any] = Depends(require_permission("purchases:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        prod = conn.execute("SELECT * FROM products WHERE id = ?", (payload.product_id,)).fetchone()
        sup = conn.execute("SELECT * FROM suppliers WHERE id = ?", (payload.supplier_id,)).fetchone()
        if not prod or not sup:
            raise HTTPException(status_code=404, detail="Product or Supplier not found")

        branch_id = user.get("branch_id") or _default_branch_id(conn)
        cnt = conn.execute("SELECT COUNT(*) AS c FROM purchases").fetchone()["c"] + 1
        pcode = f"PO-{datetime.now().year}-{cnt:04d}"
        total_cost = round(payload.quantity_ordered * payload.unit_cost, 2)
        status = "received" if payload.receive_immediately else "ordered"
        qty_received = payload.quantity_ordered if payload.receive_immediately else 0
        received_date = today_str if payload.receive_immediately else ""

        cur = conn.execute(
            """
            INSERT INTO purchases (
                purchase_code, supplier_id, branch_id, product_id, quantity_ordered,
                quantity_received, unit_cost, total_cost, purchase_date, expected_date,
                received_date, status, notes, created_by_id, created_by_name, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pcode, payload.supplier_id, branch_id, payload.product_id, payload.quantity_ordered,
                qty_received, payload.unit_cost, total_cost,
                payload.purchase_date or today_str, payload.expected_date or "",
                received_date, status, payload.notes or "", user["id"], user["full_name"], now_iso,
            ),
        )
        po_id = cur.lastrowid

        if payload.receive_immediately:
            _apply_purchase_receipt(conn, po_id, payload.quantity_ordered, user, "Confirmed & received on creation")

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Created purchase order",
            entity_type="purchase",
            entity_id=str(po_id),
            details=f"{pcode}: {payload.quantity_ordered}x {prod['name']} from {sup['name']} ({status})",
        )
        run_operational_scan(conn)
        created = row_to_dict(conn.execute("SELECT * FROM purchases WHERE id = ?", (po_id,)).fetchone())
    event_bus.publish("purchase_updated", {"purchase_id": po_id})
    event_bus.publish("inventory_updated", {"product_id": payload.product_id})
    return {"purchase": created}


def _apply_purchase_receipt(conn, po_id: int, qty_to_add: int, user: Dict[str, Any], notes: str) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    po = conn.execute("SELECT * FROM purchases WHERE id = ?", (po_id,)).fetchone()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")

    inv = conn.execute("SELECT * FROM inventory WHERE product_id = ?", (po["product_id"],)).fetchone()
    prev_qty = inv["available_quantity"]
    new_qty = prev_qty + qty_to_add
    conn.execute(
        "UPDATE inventory SET available_quantity = ?, last_updated_at = ? WHERE product_id = ?",
        (new_qty, now_iso, po["product_id"]),
    )
    conn.execute(
        """
        INSERT INTO inventory_transactions (
            product_id, branch_id, previous_qty, delta_qty, updated_qty,
            transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
        ) VALUES (?, ?, ?, ?, ?, 'purchase_receipt', 'purchase', ?, ?, ?, ?, ?)
        """,
        (
            po["product_id"], inv["branch_id"], prev_qty, qty_to_add, new_qty,
            po["purchase_code"], notes or f"Stock received under {po['purchase_code']}",
            user["id"], user["full_name"], now_iso,
        ),
    )
    total_received = po["quantity_received"] + qty_to_add if po["status"] != "received" else po["quantity_received"]
    # If called from receive_immediately, quantity_received was already set to quantity_ordered
    if po["status"] == "received" and po["quantity_received"] == qty_to_add:
        total_received = po["quantity_received"]
    new_status = "received" if total_received >= po["quantity_ordered"] else "partially_received"
    conn.execute(
        "UPDATE purchases SET quantity_received = ?, received_date = ?, status = ? WHERE id = ?",
        (total_received, today_str, new_status, po_id),
    )
    return {"previous_qty": prev_qty, "added_qty": qty_to_add, "updated_qty": new_qty}


@router.post("/purchases/{purchase_id}/receive")
def receive_purchase(purchase_id: int, payload: PurchaseReceiveRequest, user: Dict[str, Any] = Depends(require_permission("purchases:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        po = conn.execute("SELECT * FROM purchases WHERE id = ?", (purchase_id,)).fetchone()
        if not po:
            raise HTTPException(status_code=404, detail="Purchase order not found")
        if po["status"] == "received":
            raise HTTPException(status_code=400, detail="Purchase order has already been fully received")

        remaining = po["quantity_ordered"] - po["quantity_received"]
        qty = payload.quantity_received if payload.quantity_received is not None else remaining
        if qty <= 0 or qty > remaining:
            raise HTTPException(status_code=400, detail=f"Invalid receive quantity (remaining: {remaining})")

        res = _apply_purchase_receipt(conn, purchase_id, qty, user, payload.notes or "Confirmed supplier stock receipt")
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Confirmed purchase receipt",
            entity_type="purchase",
            entity_id=str(purchase_id),
            details=f"{po['purchase_code']}: +{qty} units added (stock: {res['previous_qty']} -> {res['updated_qty']})",
        )
        run_operational_scan(conn)
        updated_po = row_to_dict(conn.execute("SELECT * FROM purchases WHERE id = ?", (purchase_id,)).fetchone())
    event_bus.publish("purchase_updated", {"purchase_id": purchase_id})
    event_bus.publish("inventory_updated", {"product_id": po["product_id"]})
    return {"purchase": updated_po, "inventory_update": res}
