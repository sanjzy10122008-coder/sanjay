from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
import sqlite3

from app.database import utc_now_iso


def _today_date() -> date:
    return datetime.now().date()


def _parse_date(val: str) -> Optional[date]:
    if not val:
        return None
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        return None


def _upsert_notification(
    conn: sqlite3.Connection,
    *,
    dedupe_key: str,
    category: str,
    title: str,
    description: str,
    priority: str,
    related_entity_type: str,
    related_entity_id: str,
    related_label: str,
    responsible_role: str,
    responsible_person: str,
    action_required: str,
) -> None:
    existing = conn.execute(
        "SELECT id FROM notifications WHERE dedupe_key = ? AND is_resolved = 0",
        (dedupe_key,),
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE notifications
            SET title = ?, description = ?, priority = ?, responsible_person = ?, action_required = ?
            WHERE id = ?
            """,
            (title, description, priority, responsible_person, action_required, existing["id"]),
        )
        return
    conn.execute(
        """
        INSERT INTO notifications (
            dedupe_key, category, title, description, priority,
            related_entity_type, related_entity_id, related_label,
            responsible_role, responsible_person, action_required,
            is_read, is_resolved, resolved_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?)
        """,
        (
            dedupe_key, category, title, description, priority,
            related_entity_type, related_entity_id, related_label,
            responsible_role, responsible_person, action_required, utc_now_iso(),
        ),
    )


def _resolve_by_prefix_or_key(conn: sqlite3.Connection, dedupe_key: str) -> None:
    conn.execute(
        """
        UPDATE notifications
        SET is_resolved = 1, resolved_at = ?
        WHERE dedupe_key = ? AND is_resolved = 0
        """,
        (utc_now_iso(), dedupe_key),
    )


def run_operational_scan(conn: sqlite3.Connection) -> Dict[str, int]:
    """Scan all operational records, enforce delivery reminders/delays, and sync deduplicated notifications."""
    today = _today_date()
    today_str = today.isoformat()
    now_iso = utc_now_iso()
    stats = {"alerts_active": 0, "orders_marked_delayed": 0, "reminders_logged": 0}

    # 1. Inventory Low Stock & Depletion
    inv_rows = conn.execute(
        """
        SELECT p.id AS product_id, p.sku, p.name, p.category, p.reorder_threshold,
               i.available_quantity
        FROM products p
        JOIN inventory i ON i.product_id = p.id
        WHERE p.status = 'active'
        """
    ).fetchall()

    for r in inv_rows:
        pid = r["product_id"]
        qty = r["available_quantity"]
        thresh = r["reorder_threshold"]
        if qty == 0:
            _resolve_by_prefix_or_key(conn, f"inv_low:{pid}")
            _upsert_notification(
                conn,
                dedupe_key=f"inv_empty:{pid}",
                category="inventory",
                title=f"Stock Depleted: {r['name']} ({r['sku']})",
                description=f"Available stock has reached 0 units (threshold: {thresh}). Sales for this SKU are blocked until restocked.",
                priority="critical",
                related_entity_type="product",
                related_entity_id=str(pid),
                related_label=f"{r['sku']} - {r['name']}",
                responsible_role="Inventory Manager",
                responsible_person="Inventory Manager",
                action_required=f"Create purchase order for at least {max(thresh * 2, 20)} units immediately.",
            )
        elif qty <= thresh:
            _resolve_by_prefix_or_key(conn, f"inv_empty:{pid}")
            suggested = max((thresh * 2) - qty, thresh)
            _upsert_notification(
                conn,
                dedupe_key=f"inv_low:{pid}",
                category="inventory",
                title=f"Low Stock Alert: {r['name']} ({r['sku']})",
                description=f"Available stock is {qty} units, at or below reorder threshold of {thresh}.",
                priority="high",
                related_entity_type="product",
                related_entity_id=str(pid),
                related_label=f"{r['sku']} - {r['name']}",
                responsible_role="Inventory Manager",
                responsible_person="Inventory Manager",
                action_required=f"Replenish {suggested} units via Purchase Management.",
            )
        else:
            _resolve_by_prefix_or_key(conn, f"inv_empty:{pid}")
            _resolve_by_prefix_or_key(conn, f"inv_low:{pid}")

    # Unusual stock movement (large single deductions >= 25 units or damage events in last 48h)
    unusual_txs = conn.execute(
        """
        SELECT t.id, t.product_id, t.previous_qty, t.delta_qty, t.updated_qty, t.transaction_type, t.created_at,
               p.name, p.sku
        FROM inventory_transactions t
        JOIN products p ON p.id = t.product_id
        WHERE t.created_at >= ?
          AND (
            t.transaction_type = 'damage'
            OR (t.delta_qty < 0 AND ABS(t.delta_qty) >= 25)
            OR (t.previous_qty > 0 AND t.delta_qty < 0 AND (ABS(t.delta_qty) * 1.0 / t.previous_qty) >= 0.45 AND ABS(t.delta_qty) >= 10)
          )
        """,
        ((today - timedelta(days=2)).isoformat(),),
    ).fetchall()
    for tx in unusual_txs:
        _upsert_notification(
            conn,
            dedupe_key=f"inv_unusual:{tx['id']}",
            category="inventory",
            title=f"Unusual Stock Movement: {tx['name']}",
            description=f"{tx['transaction_type'].title()} changed stock from {tx['previous_qty']} to {tx['updated_qty']} ({tx['delta_qty']} units).",
            priority="medium" if tx["transaction_type"] != "damage" else "high",
            related_entity_type="product",
            related_entity_id=str(tx["product_id"]),
            related_label=f"{tx['sku']} - {tx['name']}",
            responsible_role="Inventory Manager",
            responsible_person="Inventory Manager",
            action_required="Review inventory transaction log and verify replenishment plan.",
        )

    # 2. Employee Attendance & Emergency Exit Notifications
    active_emps = conn.execute(
        "SELECT id, employee_code, full_name, department FROM employees WHERE employment_status = 'active'"
    ).fetchall()
    today_att_map = {
        row["employee_id"]: dict(row)
        for row in conn.execute("SELECT * FROM attendance WHERE attendance_date = ?", (today_str,)).fetchall()
    }

    for emp in active_emps:
        eid = emp["id"]
        att = today_att_map.get(eid)
        if not att:
            _upsert_notification(
                conn,
                dedupe_key=f"emp_absent:{eid}:{today_str}",
                category="employees",
                title=f"Missing Attendance: {emp['full_name']} ({emp['employee_code']})",
                description=f"No biometric check-in recorded today ({today_str}) for {emp['department']}.",
                priority="medium",
                related_entity_type="employee",
                related_entity_id=str(eid),
                related_label=f"{emp['employee_code']} - {emp['full_name']}",
                responsible_role="Manager",
                responsible_person="Operations Manager",
                action_required="Verify employee shift status or remind employee to complete biometric check-in.",
            )
        else:
            _resolve_by_prefix_or_key(conn, f"emp_absent:{eid}:{today_str}")
            if att["status"] == "late":
                _upsert_notification(
                    conn,
                    dedupe_key=f"emp_late:{eid}:{today_str}",
                    category="employees",
                    title=f"Late Arrival: {emp['full_name']} ({emp['employee_code']})",
                    description=f"Checked in at {att['check_in_time']} on {today_str} after shift start threshold.",
                    priority="low",
                    related_entity_type="employee",
                    related_entity_id=str(eid),
                    related_label=f"{emp['employee_code']} - {emp['full_name']}",
                    responsible_role="Manager",
                    responsible_person="Operations Manager",
                    action_required="Acknowledge late arrival in attendance log.",
                )

    # Missing check-outs from past dates
    missing_co = conn.execute(
        """
        SELECT a.id, a.employee_id, a.attendance_date, a.check_in_time, e.employee_code, e.full_name
        FROM attendance a
        JOIN employees e ON e.id = a.employee_id
        WHERE a.attendance_date < ?
          AND a.check_in_time != ''
          AND (a.check_out_time IS NULL OR a.check_out_time = '')
          AND a.status != 'emergency_exit'
        """,
        (today_str,),
    ).fetchall()
    active_missing_ids = set()
    for m in missing_co:
        active_missing_ids.add(m["id"])
        _upsert_notification(
            conn,
            dedupe_key=f"emp_missing_co:{m['id']}",
            category="employees",
            title=f"Missing Check-Out: {m['full_name']} ({m['employee_code']})",
            description=f"Employee checked in at {m['check_in_time']} on {m['attendance_date']} but has no verified check-out.",
            priority="high",
            related_entity_type="attendance",
            related_entity_id=str(m["id"]),
            related_label=f"{m['employee_code']} - {m['attendance_date']}",
            responsible_role="Manager",
            responsible_person="Operations Manager",
            action_required="Verify departure time with employee or log manager attendance exception.",
        )

    # Resolve any missing check-out notifications that were fixed
    for row in conn.execute(
        "SELECT id, dedupe_key FROM notifications WHERE dedupe_key LIKE 'emp_missing_co:%' AND is_resolved = 0"
    ).fetchall():
        try:
            att_id = int(row["dedupe_key"].split(":")[1])
            if att_id not in active_missing_ids:
                _resolve_by_prefix_or_key(conn, row["dedupe_key"])
        except Exception:
            pass

    # Pending emergency exits
    pending_exits = conn.execute(
        """
        SELECT ax.id, ax.employee_id, ax.reason, ax.requested_at, e.employee_code, e.full_name
        FROM attendance_exceptions ax
        JOIN employees e ON e.id = ax.employee_id
        WHERE ax.status = 'pending'
        """
    ).fetchall()
    pending_exit_ids = {x["id"] for x in pending_exits}
    for x in pending_exits:
        _upsert_notification(
            conn,
            dedupe_key=f"emp_emerg:{x['id']}",
            category="employees",
            title=f"Emergency Exit Request: {x['full_name']} ({x['employee_code']})",
            description=f"Reason: {x['reason']} (Requested {x['requested_at'][:16].replace('T', ' ')})",
            priority="critical",
            related_entity_type="attendance_exception",
            related_entity_id=str(x["id"]),
            related_label=f"{x['employee_code']} - Emergency Exit",
            responsible_role="Manager",
            responsible_person="Operations Manager",
            action_required="Approve or reject emergency exit request in Biometric Attendance.",
        )
    for row in conn.execute(
        "SELECT dedupe_key FROM notifications WHERE dedupe_key LIKE 'emp_emerg:%' AND is_resolved = 0"
    ).fetchall():
        try:
            ex_id = int(row["dedupe_key"].split(":")[1])
            if ex_id not in pending_exit_ids:
                _resolve_by_prefix_or_key(conn, row["dedupe_key"])
        except Exception:
            pass

    # 3. CRM Overdue Follow-ups & Open Enquiries
    overdue_custs = conn.execute(
        """
        SELECT id, customer_code, name, company, next_follow_up_at, follow_up_notes
        FROM customers
        WHERE next_follow_up_at != '' AND next_follow_up_at < ? AND status != 'inactive'
        """,
        (today_str,),
    ).fetchall()
    active_crm_keys = set()
    for c in overdue_custs:
        dkey = f"crm_overdue:{c['id']}:{c['next_follow_up_at']}"
        active_crm_keys.add(dkey)
        _upsert_notification(
            conn,
            dedupe_key=dkey,
            category="customers",
            title=f"Overdue Follow-Up: {c['name']} ({c['customer_code']})",
            description=f"Scheduled follow-up on {c['next_follow_up_at']} is overdue. {c['follow_up_notes']}",
            priority="high",
            related_entity_type="customer",
            related_entity_id=str(c["id"]),
            related_label=f"{c['customer_code']} - {c['name']}",
            responsible_role="Manager",
            responsible_person="Sales / CRM Lead",
            action_required="Contact customer and log follow-up outcome in Customer Management.",
        )
    for row in conn.execute(
        "SELECT dedupe_key FROM notifications WHERE dedupe_key LIKE 'crm_overdue:%' AND is_resolved = 0"
    ).fetchall():
        if row["dedupe_key"] not in active_crm_keys:
            _resolve_by_prefix_or_key(conn, row["dedupe_key"])

    open_enquiries = conn.execute(
        """
        SELECT ci.id, ci.customer_id, ci.summary, ci.created_at, c.name, c.customer_code
        FROM customer_interactions ci
        JOIN customers c ON c.id = ci.customer_id
        WHERE ci.interaction_type = 'enquiry' AND ci.completed = 0
        """
    ).fetchall()
    open_enq_ids = {e["id"] for e in open_enquiries}
    for e in open_enquiries:
        _upsert_notification(
            conn,
            dedupe_key=f"crm_enquiry:{e['id']}",
            category="customers",
            title=f"Open Customer Enquiry: {e['name']}",
            description=f"{e['summary']}",
            priority="medium",
            related_entity_type="customer",
            related_entity_id=str(e["customer_id"]),
            related_label=f"{e['customer_code']} - {e['name']}",
            responsible_role="Billing Operator",
            responsible_person="CRM Desk",
            action_required="Respond to enquiry and mark interaction completed.",
        )
    for row in conn.execute(
        "SELECT dedupe_key FROM notifications WHERE dedupe_key LIKE 'crm_enquiry:%' AND is_resolved = 0"
    ).fetchall():
        try:
            enq_id = int(row["dedupe_key"].split(":")[1])
            if enq_id not in open_enq_ids:
                _resolve_by_prefix_or_key(conn, row["dedupe_key"])
        except Exception:
            pass

    # 4. Delivery Two-Day Advance Reminders & Delay Prevention
    orders = conn.execute("SELECT * FROM orders").fetchall()
    for o in orders:
        oid = o["id"]
        ocode = o["order_code"]
        status = o["status"]
        exp = _parse_date(o["expected_delivery_date"])
        if status == "Delivered":
            for prefix in ("del_2day", "del_1day", "del_warn", "del_delayed"):
                for row in conn.execute(
                    "SELECT dedupe_key FROM notifications WHERE dedupe_key LIKE ? AND is_resolved = 0",
                    (f"{prefix}:{oid}%",),
                ).fetchall():
                    _resolve_by_prefix_or_key(conn, row["dedupe_key"])
            continue

        if not exp:
            continue
        days_left = (exp - today).days

        if days_left == 2:
            dkey = f"del_2day:{oid}:{o['expected_delivery_date']}"
            _upsert_notification(
                conn,
                dedupe_key=dkey,
                category="deliveries",
                title=f"2-Day Delivery Reminder: {ocode}",
                description=(
                    f"Order {ocode} ({o['counterparty_name']} — {o['product_summary']}) is expected on "
                    f"{o['expected_delivery_date']} (2 days remaining). Current status: {status}. "
                    f"Responsible: {o['assigned_manager_name']}."
                ),
                priority="medium",
                related_entity_type="order",
                related_entity_id=str(oid),
                related_label=f"{ocode} - {o['counterparty_name']}",
                responsible_role="Delivery Manager",
                responsible_person=o["assigned_manager_name"],
                action_required="Verify carrier dispatch and confirm readiness before delivery deadline.",
            )
            has_log = conn.execute(
                "SELECT id FROM deliveries WHERE order_id = ? AND event_type = 'reminder_2day'",
                (oid,),
            ).fetchone()
            if not has_log:
                conn.execute(
                    """
                    INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
                    VALUES (?, 'reminder_2day', ?, ?, '', 'INDUSTRYX Scheduler', ?)
                    """,
                    (oid, status, f"Automatic 2-day advance reminder sent to {o['assigned_manager_name']}.", now_iso),
                )
                stats["reminders_logged"] += 1

        elif days_left == 1:
            dkey = f"del_1day:{oid}:{o['expected_delivery_date']}"
            _upsert_notification(
                conn,
                dedupe_key=dkey,
                category="deliveries",
                title=f"Final Preparation Reminder (Tomorrow): {ocode}",
                description=(
                    f"Order {ocode} ({o['counterparty_name']}) is due tomorrow ({o['expected_delivery_date']}, 1 day remaining). "
                    f"Current status: {status}. Responsible: {o['assigned_manager_name']}."
                ),
                priority="high",
                related_entity_type="order",
                related_entity_id=str(oid),
                related_label=f"{ocode} - {o['counterparty_name']}",
                responsible_role="Delivery Manager",
                responsible_person=o["assigned_manager_name"],
                action_required="Confirm final transit status and receiving dock readiness.",
            )
            has_log = conn.execute(
                "SELECT id FROM deliveries WHERE order_id = ? AND event_type = 'reminder_1day'",
                (oid,),
            ).fetchone()
            if not has_log:
                conn.execute(
                    """
                    INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
                    VALUES (?, 'reminder_1day', ?, ?, '', 'INDUSTRYX Scheduler', ?)
                    """,
                    (oid, status, f"Final 24-hour preparation reminder issued for {o['expected_delivery_date']}.", now_iso),
                )
                stats["reminders_logged"] += 1

        elif days_left == 0 and status in ("Order Placed", "Processing", "Dispatched"):
            _upsert_notification(
                conn,
                dedupe_key=f"del_warn:{oid}:{today_str}",
                category="deliveries",
                title=f"Delivery Deadline Warning (Due Today): {ocode}",
                description=(
                    f"Order {ocode} ({o['counterparty_name']}) is due today ({o['expected_delivery_date']}) "
                    f"but remains at '{status}'. Immediate status update requested."
                ),
                priority="high",
                related_entity_type="order",
                related_entity_id=str(oid),
                related_label=f"{ocode} - {o['counterparty_name']}",
                responsible_role="Delivery Manager",
                responsible_person=o["assigned_manager_name"],
                action_required="Update delivery progress to In Transit / Out for Delivery or confirm arrival.",
            )

        elif days_left < 0:
            if status != "Delayed":
                conn.execute(
                    "UPDATE orders SET status = 'Delayed', updated_at = ? WHERE id = ?",
                    (now_iso, oid),
                )
                conn.execute(
                    """
                    INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
                    VALUES (?, 'delayed', 'Delayed', ?, 'Expected delivery date passed without delivery confirmation.', 'INDUSTRYX Delay Guard', ?)
                    """,
                    (oid, f"Auto-escalated: expected delivery date {o['expected_delivery_date']} passed without confirmation.", now_iso),
                )
                if o["supplier_id"]:
                    conn.execute(
                        "UPDATE suppliers SET delayed_orders = delayed_orders + 1 WHERE id = ?",
                        (o["supplier_id"],),
                    )
                stats["orders_marked_delayed"] += 1

            _upsert_notification(
                conn,
                dedupe_key=f"del_delayed:{oid}",
                category="deliveries",
                title=f"DELAYED SHIPMENT ESCALATION: {ocode}",
                description=(
                    f"Order {ocode} ({o['counterparty_name']} — {o['product_summary']}) missed its expected delivery date "
                    f"({o['expected_delivery_date']}, {abs(days_left)} day(s) overdue) without confirmation."
                ),
                priority="critical",
                related_entity_type="order",
                related_entity_id=str(oid),
                related_label=f"{ocode} - {o['counterparty_name']}",
                responsible_role="Manager",
                responsible_person=o["assigned_manager_name"],
                action_required="Record delay reason, contact carrier/supplier, and escalate to Manager.",
            )

    stats["alerts_active"] = conn.execute(
        "SELECT COUNT(*) AS c FROM notifications WHERE is_resolved = 0"
    ).fetchone()["c"]
    return stats


def compute_operational_insights(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Analyze live database records and emit grounded operational insights."""
    insights: List[Dict[str, Any]] = []
    now_iso = utc_now_iso()
    today = _today_date()
    today_str = today.isoformat()

    # 1. Low stock / depleted products -> replenishment recommendations
    low_items = conn.execute(
        """
        SELECT p.id, p.sku, p.name, p.reorder_threshold, p.cost_price, i.available_quantity
        FROM products p
        JOIN inventory i ON i.product_id = p.id
        WHERE p.status = 'active' AND i.available_quantity <= p.reorder_threshold
        ORDER BY i.available_quantity ASC
        """
    ).fetchall()
    for p in low_items:
        qty = p["available_quantity"]
        thresh = p["reorder_threshold"]
        rec_qty = max((thresh * 2) - qty, thresh)
        insights.append({
            "id": f"insight-low-stock-{p['id']}",
            "category": "Inventory",
            "detected_issue": "Stock depleted" if qty == 0 else "Stock running below reorder threshold",
            "affected_record": f"{p['sku']} — {p['name']}",
            "record_module": "inventory",
            "priority": "critical" if qty == 0 else "high",
            "supporting_data": f"Available: {qty} units | Reorder threshold: {thresh} units | Est. restock cost: ${rec_qty * p['cost_price']:,.2f}",
            "suggested_action": f"Create supplier purchase order for {rec_qty} units.",
            "detected_at": now_iso,
        })

    # 2. Sudden sales increase / unusual stock movement (compare last 24h vs 7-day daily avg)
    last_24h_cutoff = (today - timedelta(days=1)).isoformat()
    prior_7d_cutoff = (today - timedelta(days=8)).isoformat()
    movement_rows = conn.execute(
        """
        SELECT p.id, p.sku, p.name, i.available_quantity,
               COALESCE(SUM(CASE WHEN s.created_at >= ? THEN si.quantity ELSE 0 END), 0) AS recent_qty,
               COALESCE(SUM(CASE WHEN s.created_at >= ? AND s.created_at < ? THEN si.quantity ELSE 0 END), 0) AS baseline_7d_qty
        FROM products p
        JOIN inventory i ON i.product_id = p.id
        LEFT JOIN sale_items si ON si.product_id = p.id
        LEFT JOIN sales s ON s.id = si.sale_id
        GROUP BY p.id
        """,
        (last_24h_cutoff, prior_7d_cutoff, last_24h_cutoff),
    ).fetchall()
    for m in movement_rows:
        recent = m["recent_qty"]
        baseline_daily = m["baseline_7d_qty"] / 7.0
        if recent >= 5 and ((baseline_daily > 0 and recent >= baseline_daily * 1.8) or (baseline_daily == 0 and recent >= 8)):
            base_text = f"{baseline_daily:.1f} units/day" if baseline_daily > 0 else "0 units/day in prior 7 days"
            insights.append({
                "id": f"insight-sales-spike-{m['id']}",
                "category": "Sales & Stock Velocity",
                "detected_issue": "Unusual stock movement from elevated sales velocity",
                "affected_record": f"{m['sku']} — {m['name']}",
                "record_module": "analytics",
                "priority": "medium",
                "supporting_data": f"Sold {recent} units in last 24–48h vs prior 7-day avg of {base_text}. Remaining stock: {m['available_quantity']} units.",
                "suggested_action": "Monitor stock depletion rate and pre-schedule supplier replenishment if trend continues.",
                "detected_at": now_iso,
            })

    # 3. Approaching or overdue delivery deadlines
    due_orders = conn.execute(
        """
        SELECT id, order_code, counterparty_name, expected_delivery_date, status, assigned_manager_name
        FROM orders
        WHERE status != 'Delivered'
        ORDER BY expected_delivery_date ASC
        """
    ).fetchall()
    for o in due_orders:
        exp = _parse_date(o["expected_delivery_date"])
        if not exp:
            continue
        days_left = (exp - today).days
        if days_left < 0:
            insights.append({
                "id": f"insight-delivery-late-{o['id']}",
                "category": "Delivery & Supply Chain",
                "detected_issue": "Delivery deadline passed without confirmation",
                "affected_record": f"{o['order_code']} — {o['counterparty_name']}",
                "record_module": "deliveries",
                "priority": "critical",
                "supporting_data": f"Expected: {o['expected_delivery_date']} ({abs(days_left)} day(s) overdue) | Status: {o['status']} | Owner: {o['assigned_manager_name']}",
                "suggested_action": "Escalate with supplier/carrier, record delay reason, and update revised ETA.",
                "detected_at": now_iso,
            })
        elif days_left <= 2 and o["status"] in ("Order Placed", "Processing", "Dispatched"):
            insights.append({
                "id": f"insight-delivery-due-{o['id']}",
                "category": "Delivery & Supply Chain",
                "detected_issue": "Delivery deadline approaching with early-stage status",
                "affected_record": f"{o['order_code']} — {o['counterparty_name']}",
                "record_module": "deliveries",
                "priority": "high" if days_left <= 1 else "medium",
                "supporting_data": f"Expected: {o['expected_delivery_date']} ({days_left} day(s) left) | Current status: {o['status']} | Owner: {o['assigned_manager_name']}",
                "suggested_action": "Check carrier dispatch progress and update order status.",
                "detected_at": now_iso,
            })

    # 4. Missing employee check-outs
    missing_co = conn.execute(
        """
        SELECT a.id, a.attendance_date, a.check_in_time, e.employee_code, e.full_name, e.department
        FROM attendance a
        JOIN employees e ON e.id = a.employee_id
        WHERE a.attendance_date < ? AND a.check_in_time != '' AND (a.check_out_time IS NULL OR a.check_out_time = '') AND a.status != 'emergency_exit'
        """,
        (today_str,),
    ).fetchall()
    for m in missing_co:
        insights.append({
            "id": f"insight-missing-co-{m['id']}",
            "category": "Workforce Attendance",
            "detected_issue": "Employee check-out missing on completed shift date",
            "affected_record": f"{m['employee_code']} — {m['full_name']} ({m['department']})",
            "record_module": "attendance",
            "priority": "high",
            "supporting_data": f"Date: {m['attendance_date']} | Check-in: {m['check_in_time']} | Check-out: Missing",
            "suggested_action": "Request employee verification or record manager attendance exception.",
            "detected_at": now_iso,
        })

    # 5. Overdue customer follow-ups
    overdue_crm = conn.execute(
        """
        SELECT id, customer_code, name, company, next_follow_up_at, lead_stage
        FROM customers
        WHERE next_follow_up_at != '' AND next_follow_up_at < ? AND status != 'inactive'
        """,
        (today_str,),
    ).fetchall()
    for c in overdue_crm:
        insights.append({
            "id": f"insight-crm-overdue-{c['id']}",
            "category": "Customer CRM",
            "detected_issue": "Customer follow-up date is overdue",
            "affected_record": f"{c['customer_code']} — {c['name']} ({c['company'] or 'Individual'})",
            "record_module": "customers",
            "priority": "medium",
            "supporting_data": f"Scheduled follow-up: {c['next_follow_up_at']} | Stage: {c['lead_stage']}",
            "suggested_action": "Complete follow-up call/email and reschedule next action date.",
            "detected_at": now_iso,
        })

    # 6. Repeatedly delayed suppliers
    sup_rows = conn.execute(
        """
        SELECT id, supplier_code, name, total_orders, delayed_orders, on_time_rate
        FROM suppliers
        WHERE delayed_orders >= 2 OR (total_orders >= 2 AND on_time_rate < 85.0)
        """
    ).fetchall()
    for s in sup_rows:
        insights.append({
            "id": f"insight-supplier-delay-{s['id']}",
            "category": "Supplier Performance",
            "detected_issue": "Supplier has recurring delivery delays",
            "affected_record": f"{s['supplier_code']} — {s['name']}",
            "record_module": "supply_chain",
            "priority": "high",
            "supporting_data": f"Delayed orders: {s['delayed_orders']} of {s['total_orders']} total | On-time rate: {s['on_time_rate']:.1f}%",
            "suggested_action": "Review SLA with supplier and allocate secondary backup vendor for critical SKUs.",
            "detected_at": now_iso,
        })

    priority_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    insights.sort(key=lambda x: priority_rank.get(x["priority"], 4))
    return insights
