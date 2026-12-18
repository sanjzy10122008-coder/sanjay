from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.auth import ROLE_DEFINITIONS, hash_biometric_template, hash_password
from app.database import db_session, log_activity, utc_now_iso
from app.intelligence import run_operational_scan


def ensure_roles_and_settings(conn) -> None:
    now_iso = utc_now_iso()
    for slug, info in ROLE_DEFINITIONS.items():
        perms_json = json.dumps({"modules": info["modules"], "permissions": info["permissions"]})
        existing = conn.execute("SELECT id FROM roles WHERE slug = ?", (slug,)).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO roles (name, slug, description, permissions_json) VALUES (?, ?, ?, ?)",
                (info["name"], slug, info["description"], perms_json),
            )
        else:
            conn.execute(
                "UPDATE roles SET name = ?, description = ?, permissions_json = ? WHERE slug = ?",
                (info["name"], info["description"], perms_json, slug),
            )

    defaults = {
        "work_start_time": "09:15",
        "work_end_time": "17:30",
        "delivery_reminder_days": "2",
        "biometric_mode": "simulated",
        "auto_refresh_interval_sec": "15",
    }
    for k, v in defaults.items():
        conn.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, updated_at) VALUES (?, ?, ?)",
            (k, v, now_iso),
        )


def seed_database_if_empty() -> None:
    now = datetime.now()
    today = now.date()
    today_str = today.isoformat()
    now_iso = utc_now_iso()

    with db_session() as conn:
        ensure_roles_and_settings(conn)
        biz_count = conn.execute("SELECT COUNT(*) AS c FROM businesses").fetchone()["c"]
        if biz_count > 0:
            run_operational_scan(conn)
            return

        # 1. Business & Branches
        logo_svg = (
            '<svg viewBox="0 0 40 40" fill="none" xmlns="http://www.w3.org/2000/svg">'
            '<rect width="40" height="40" rx="10" fill="#0F2942"/>'
            '<path d="M11 28V12L20 8L29 12V28L20 32L11 28Z" stroke="#14B8A6" stroke-width="2.5"/>'
            '<path d="M20 8V32M11 16L29 24M29 16L11 24" stroke="#38BDF8" stroke-width="1.8"/>'
            '</svg>'
        )
        biz_cur = conn.execute(
            """
            INSERT INTO businesses (
                name, logo_svg, industry_type, location, contact_email, contact_phone,
                website, operating_hours, operating_details, registration_number,
                tax_id, currency, tax_rate, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Apex Precision Industries Ltd.",
                logo_svg,
                "Industrial Manufacturing & Supply Distribution",
                "480 Harbor Industrial Pkwy, Austin, TX 78701",
                "ops@apexprecision.io",
                "+1 (512) 555-0194",
                "https://apexprecision.io",
                "Mon–Sat 08:30 – 18:30 CST",
                "24/7 automated warehouse fulfillment with dual-shift assembly and regional B2B logistics.",
                "REG-TX-2021-88412",
                "EIN-74-3920184",
                "USD",
                8.25,
                now_iso,
                now_iso,
            ),
        )
        biz_id = biz_cur.lastrowid

        b1_id = conn.execute(
            """
            INSERT INTO branches (business_id, name, code, location, phone, manager_name, is_headquarters, status, created_at)
            VALUES (?, 'Central Operations Plant', 'HQ-001', '480 Harbor Industrial Pkwy, Austin, TX', '+1 (512) 555-0194', 'Elena Vance', 1, 'active', ?)
            """,
            (biz_id, now_iso),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO branches (business_id, name, code, location, phone, manager_name, is_headquarters, status, created_at)
            VALUES (?, 'North Logistics Hub', 'BR-002', '1290 Freight Corridor Rd, Dallas, TX', '+1 (214) 555-0148', 'Marcus Thorne', 0, 'active', ?)
            """,
            (biz_id, now_iso),
        )

        # 2. Users for all 6 Roles
        role_rows = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM roles").fetchall()}
        demo_users = [
            ("admin", "Elena Vance", "elena.vance@apexprecision.io", "Admin@123", "admin"),
            ("manager", "Marcus Thorne", "marcus.thorne@apexprecision.io", "Manager@123", "manager"),
            ("staff", "Priya Nair", "priya.nair@apexprecision.io", "Staff@123", "staff"),
            ("inventory", "Liam O'Connor", "liam.oconnor@apexprecision.io", "Inventory@123", "inventory_manager"),
            ("billing", "Sofia Alvarez", "sofia.alvarez@apexprecision.io", "Billing@123", "billing_operator"),
            ("delivery", "Devon Brooks", "devon.brooks@apexprecision.io", "Delivery@123", "delivery_manager"),
        ]
        user_ids = {}
        for uname, fname, email, pw, rslug in demo_users:
            pw_hash, pw_salt = hash_password(pw)
            uid = conn.execute(
                """
                INSERT INTO users (business_id, branch_id, role_id, username, full_name, email, password_hash, password_salt, status, last_login_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (biz_id, b1_id, role_rows[rslug], uname, fname, email, pw_hash, pw_salt, now_iso, now_iso),
            ).lastrowid
            user_ids[rslug] = uid

        # 3. Suppliers
        suppliers_seed = [
            ("SUP-0001", "Titan Robotics & Drives", "Henrik Lindqvist", "orders@titanrobotics.com", "+1-312-555-0181", "Chicago, IL", "Servo Motors, PLC Controllers", 96.4, 14, 1, 4.9),
            ("SUP-0002", "Vanguard Industrial Sensors", "Mei Chen", "supply@vanguardsensors.io", "+1-408-555-0122", "San Jose, CA", "Proximity Sensors, Thermal Modules", 72.7, 11, 3, 3.8),
            ("SUP-0003", "Keystone Metalworks Co.", "Robert Miller", "sales@keystonemetals.com", "+1-412-555-0167", "Pittsburgh, PA", "CNC Aluminum Housings, Bearings", 94.0, 16, 1, 4.7),
            ("SUP-0004", "VoltCore Power Systems", "Aisha Patel", "dispatch@voltcorepower.com", "+1-713-555-0190", "Houston, TX", "24V Power Supplies, UPS Units", 89.5, 10, 1, 4.5),
            ("SUP-0005", "Meridian Packaging & Safety", "Carlos Gomez", "fulfillment@meridianpack.com", "+1-210-555-0133", "San Antonio, TX", "Safety Gear, ESD Packaging", 98.0, 20, 0, 4.9),
        ]
        sup_ids = []
        for s in suppliers_seed:
            sid = conn.execute(
                """
                INSERT INTO suppliers (
                    supplier_code, name, contact_person, email, phone, address,
                    products_supplied, on_time_rate, total_orders, delayed_orders, rating, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (*s, now_iso),
            ).lastrowid
            sup_ids.append(sid)

        # 4. Products + Inventory
        products_seed = [
            ("SKU-1001", "AC Servo Motor 1.5kW", "Automation", "unit", 480.00, 310.00, 15, sup_ids[0], 42, "High-torque brushless industrial servo motor"),
            ("SKU-1002", "PLC Edge Controller X8", "Automation", "unit", 890.00, 560.00, 10, sup_ids[0], 8, "8-channel Ethernet/IP industrial controller"),
            ("SKU-1003", "Inductive Proximity Sensor M12", "Sensors", "pcs", 45.00, 22.00, 25, sup_ids[1], 19, "Shielded IP67 industrial proximity sensor"),
            ("SKU-1004", "Infrared Thermal Vision Module", "Sensors", "unit", 320.00, 195.00, 12, sup_ids[1], 28, "Continuous thermal monitoring array"),
            ("SKU-1005", "CNC Billet Gearbox Housing", "Mechanical", "unit", 215.00, 125.00, 15, sup_ids[2], 54, "Anodized 6061-T6 precision housing"),
            ("SKU-1006", "Ceramic Hybrid Ball Bearing 6208", "Mechanical", "pcs", 68.00, 34.00, 30, sup_ids[2], 110, "High-RPM low-friction industrial bearing"),
            ("SKU-1007", "DIN-Rail 24V 20A Power Supply", "Electrical", "unit", 145.00, 82.00, 18, sup_ids[3], 36, "Redundant industrial switching power supply"),
            ("SKU-1008", "Smart Rack UPS 3000VA", "Electrical", "unit", 740.00, 490.00, 6, sup_ids[3], 14, "Online double-conversion backup UPS"),
            ("SKU-1009", "Anti-Static ESD Work Mat Kit", "Safety & Packaging", "kit", 38.00, 16.50, 20, sup_ids[4], 65, "Grounded ESD protection mat with wrist strap"),
            ("SKU-1010", "Heavy-Duty Pallet Strapping Roll", "Safety & Packaging", "roll", 55.00, 27.00, 15, sup_ids[4], 0, "High-tensile PET industrial strapping"),
        ]
        prod_ids = []
        for idx, p in enumerate(products_seed):
            sku, name, cat, unit, price, cost, thresh, sup_id, qty, desc = p
            pid = conn.execute(
                """
                INSERT INTO products (
                    business_id, sku, name, category, unit, unit_price, cost_price,
                    reorder_threshold, supplier_id, description, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (biz_id, sku, name, cat, unit, price, cost, thresh, sup_id, desc, now_iso),
            ).lastrowid
            prod_ids.append(pid)
            conn.execute(
                """
                INSERT INTO inventory (product_id, branch_id, available_quantity, reserved_quantity, damaged_quantity, last_updated_at)
                VALUES (?, ?, ?, 0, ?, ?)
                """,
                (pid, b1_id, qty, 2 if idx == 4 else 0, now_iso),
            )
            conn.execute(
                """
                INSERT INTO inventory_transactions (
                    product_id, branch_id, previous_qty, delta_qty, updated_qty,
                    transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
                ) VALUES (?, ?, 0, ?, ?, 'initial', 'seed', ?, 'Opening warehouse inventory', ?, 'Liam O''Connor', ?)
                """,
                (pid, b1_id, qty + (12 if idx == 0 else 0), qty + (12 if idx == 0 else 0), sku, user_ids["inventory_manager"], (today - timedelta(days=6)).isoformat() + "T09:00:00"),
            )

        # 5. Purchases
        purchases_seed = [
            ("PO-2026-0001", sup_ids[0], prod_ids[0], 30, 30, 310.0, (today - timedelta(days=6)).isoformat(), (today - timedelta(days=4)).isoformat(), "received"),
            ("PO-2026-0002", sup_ids[2], prod_ids[5], 80, 80, 34.0, (today - timedelta(days=4)).isoformat(), (today - timedelta(days=2)).isoformat(), "received"),
            ("PO-2026-0003", sup_ids[0], prod_ids[1], 20, 0, 560.0, (today - timedelta(days=1)).isoformat(), (today + timedelta(days=2)).isoformat(), "ordered"),
            ("PO-2026-0004", sup_ids[1], prod_ids[2], 50, 0, 22.0, today_str, (today + timedelta(days=3)).isoformat(), "ordered"),
        ]
        for pcode, sid, pid, qo, qr, uc, pdate, edate, st in purchases_seed:
            conn.execute(
                """
                INSERT INTO purchases (
                    purchase_code, supplier_id, branch_id, product_id, quantity_ordered,
                    quantity_received, unit_cost, total_cost, purchase_date, expected_date,
                    received_date, status, notes, created_by_id, created_by_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Liam O''Connor', ?)
                """,
                (
                    pcode, sid, b1_id, pid, qo, qr, uc, round(qo * uc, 2),
                    pdate, edate, edate if st == "received" else "", st,
                    "Standard scheduled restock", user_ids["inventory_manager"], pdate + "T10:30:00",
                ),
            )

        # 6. Customers & CRM Interactions
        customers_seed = [
            ("CUST-0001", "Solstice Robotics Inc.", "procurement@solsticerobotics.com", "+1-512-555-0241", "Solstice Robotics", "Austin, TX", "active", "won", (today + timedelta(days=4)).isoformat(), "Quarterly servo expansion review", 6840.50, 4),
            ("CUST-0002", "Kestrel Automation Group", "buying@kestrelauto.com", "+1-713-555-0299", "Kestrel Automation", "Houston, TX", "active", "won", (today - timedelta(days=2)).isoformat(), "Follow up on PLC Edge Controller quote", 4120.00, 3),
            ("CUST-0003", "Boreal Cold Logistics", "ops@borealcold.io", "+1-214-555-0277", "Boreal Cold", "Dallas, TX", "lead", "proposal", today_str, "Send updated thermal sensor volume pricing", 0.0, 0),
            ("CUST-0004", "Ironworks Fabrication LLC", "m.davis@ironworksfab.com", "+1-210-555-0215", "Ironworks Fab", "San Antonio, TX", "active", "won", "", "", 2950.00, 2),
            ("CUST-0005", "Helios Grid Storage", "supply@heliosgrid.com", "+1-480-555-0264", "Helios Grid", "Phoenix, AZ", "prospect", "qualified", (today + timedelta(days=1)).isoformat(), "Demo UPS 3000VA rack failover specs", 0.0, 0),
            ("CUST-0006", "Delta Maritime Systems", "eng@deltamaritime.com", "+1-504-555-0288", "Delta Maritime", "New Orleans, LA", "active", "won", (today - timedelta(days=1)).isoformat(), "Check bearing batch inspection feedback", 1840.00, 2),
        ]
        cust_ids = []
        for c in customers_seed:
            code, cname, cemail, cphone, ccomp, caddr, cst, clstage, nfu, fnotes, tspent, ocount = c
            cid = conn.execute(
                """
                INSERT INTO customers (
                    customer_code, name, email, phone, company, address, status, lead_stage,
                    next_follow_up_at, follow_up_notes, assigned_user_id, total_spent, orders_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, cname, cemail, cphone, ccomp, caddr, cst, clstage, nfu, fnotes, user_ids["manager"], tspent, ocount, now_iso),
            ).lastrowid
            cust_ids.append(cid)

        conn.execute(
            """
            INSERT INTO customer_interactions (customer_id, interaction_type, summary, outcome, follow_up_date, completed, user_id, user_name, created_at)
            VALUES (?, 'enquiry', 'Requested bulk lead-time & pricing for 40x Infrared Thermal Vision Modules', '', ?, 0, ?, 'Sofia Alvarez', ?)
            """,
            (cust_ids[2], today_str, user_ids["billing_operator"], now_iso),
        )
        conn.execute(
            """
            INSERT INTO customer_interactions (customer_id, interaction_type, summary, outcome, follow_up_date, completed, user_id, user_name, created_at)
            VALUES (?, 'call', 'Confirmed Q4 servo motor delivery schedule and SLA terms', 'Agreed on net-15 terms', ?, 1, ?, 'Marcus Thorne', ?)
            """,
            (cust_ids[0], (today + timedelta(days=4)).isoformat(), user_ids["manager"], (today - timedelta(days=2)).isoformat() + "T14:20:00"),
        )

        # 7. Historical Sales & Invoices across last 7 days (triggers velocity insight on SKU-1001)
        sales_seed = [
            ("INV-2026-00001", cust_ids[0], "Solstice Robotics Inc.", prod_ids[0], "AC Servo Motor 1.5kW", "SKU-1001", 2, 480.0, (today - timedelta(days=5)).isoformat() + "T11:15:00"),
            ("INV-2026-00002", cust_ids[1], "Kestrel Automation Group", prod_ids[1], "PLC Edge Controller X8", "SKU-1002", 3, 890.0, (today - timedelta(days=4)).isoformat() + "T15:40:00"),
            ("INV-2026-00003", cust_ids[3], "Ironworks Fabrication LLC", prod_ids[4], "CNC Billet Gearbox Housing", "SKU-1005", 6, 215.0, (today - timedelta(days=3)).isoformat() + "T10:10:00"),
            ("INV-2026-00004", cust_ids[5], "Delta Maritime Systems", prod_ids[5], "Ceramic Hybrid Ball Bearing 6208", "SKU-1006", 15, 68.0, (today - timedelta(days=2)).isoformat() + "T16:05:00"),
            ("INV-2026-00005", cust_ids[0], "Solstice Robotics Inc.", prod_ids[7], "Smart Rack UPS 3000VA", "SKU-1008", 2, 740.0, (today - timedelta(days=1)).isoformat() + "T13:30:00"),
            ("INV-2026-00006", cust_ids[0], "Solstice Robotics Inc.", prod_ids[0], "AC Servo Motor 1.5kW", "SKU-1001", 8, 480.0, today_str + "T10:45:00"),
            ("INV-2026-00007", cust_ids[1], "Kestrel Automation Group", prod_ids[6], "DIN-Rail 24V 20A Power Supply", "SKU-1007", 5, 145.0, today_str + "T14:20:00"),
        ]
        for inv_no, cid, cname, pid, pname, sku, qty, price, ts in sales_seed:
            sub = round(qty * price, 2)
            tax = round(sub * 0.0825, 2)
            tot = round(sub + tax, 2)
            sid = conn.execute(
                """
                INSERT INTO sales (
                    invoice_number, branch_id, customer_id, customer_name, subtotal,
                    tax_amount, discount_amount, total_amount, payment_method, status,
                    cashier_id, cashier_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0.0, ?, 'Corporate Card', 'paid', ?, 'Sofia Alvarez', ?)
                """,
                (inv_no, b1_id, cid, cname, sub, tax, tot, user_ids["billing_operator"], ts),
            ).lastrowid
            conn.execute(
                """
                INSERT INTO sale_items (sale_id, product_id, product_name, sku, quantity, unit_price, line_total)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, pid, pname, sku, qty, price, sub),
            )
            conn.execute(
                """
                INSERT INTO invoices (
                    invoice_number, sale_id, customer_id, customer_name, subtotal, tax_amount,
                    discount_amount, total_amount, payment_method, payment_status, issued_at, issued_by_id, issued_by_name
                ) VALUES (?, ?, ?, ?, ?, ?, 0.0, ?, 'Corporate Card', 'paid', ?, ?, 'Sofia Alvarez')
                """,
                (inv_no, sid, cid, cname, sub, tax, tot, ts, user_ids["billing_operator"]),
            )
            if pid == prod_ids[0]:
                # Keep inventory transaction aligned for chart & velocity math
                conn.execute(
                    """
                    INSERT INTO inventory_transactions (
                        product_id, branch_id, previous_qty, delta_qty, updated_qty,
                        transaction_type, reference_type, reference_id, notes, user_id, user_name, created_at
                    ) VALUES (?, ?, 50, ?, ?, 'sale', 'invoice', ?, ?, ?, 'Sofia Alvarez', ?)
                    """,
                    (pid, b1_id, -qty, 50 - qty, inv_no, f"Sold on {inv_no}", user_ids["billing_operator"], ts),
                )

        # 8. Biometric Devices & Employees
        dev1 = conn.execute(
            """
            INSERT INTO biometric_devices (device_code, name, location, branch_id, capabilities, integration_mode, status, last_heartbeat)
            VALUES ('DEV-FP-01', 'Main Gate Biometric Terminal', 'HQ Main Lobby', ?, 'fingerprint+face', 'simulated', 'online', ?)
            """,
            (b1_id, now_iso),
        ).lastrowid
        dev2 = conn.execute(
            """
            INSERT INTO biometric_devices (device_code, name, location, branch_id, capabilities, integration_mode, status, last_heartbeat)
            VALUES ('DEV-FP-02', 'Warehouse Bay B Scanner', 'Receiving Dock B', ?, 'fingerprint+face', 'simulated', 'online', ?)
            """,
            (b1_id, now_iso),
        ).lastrowid

        employees_seed = [
            ("EMP-0001", "Elena Vance", "Executive", "Operations Director", "elena.vance@apexprecision.io", "+1-512-555-0101", "Administrator", dev1, user_ids["admin"]),
            ("EMP-0002", "Marcus Thorne", "Operations", "Plant Operations Manager", "marcus.thorne@apexprecision.io", "+1-512-555-0102", "Manager", dev1, user_ids["manager"]),
            ("EMP-0003", "Priya Nair", "Assembly", "Senior Assembly Technician", "priya.nair@apexprecision.io", "+1-512-555-0103", "Staff", dev1, user_ids["staff"]),
            ("EMP-0004", "Liam O'Connor", "Warehouse", "Inventory Lead", "liam.oconnor@apexprecision.io", "+1-512-555-0104", "Inventory Manager", dev2, user_ids["inventory_manager"]),
            ("EMP-0005", "Sofia Alvarez", "Finance & POS", "Billing Specialist", "sofia.alvarez@apexprecision.io", "+1-512-555-0105", "Billing Operator", dev1, user_ids["billing_operator"]),
            ("EMP-0006", "Devon Brooks", "Logistics", "Fleet & Delivery Manager", "devon.brooks@apexprecision.io", "+1-512-555-0106", "Delivery Manager", dev2, user_ids["delivery_manager"]),
            ("EMP-0007", "Arjun Mehta", "Quality Control", "QA Inspector", "arjun.mehta@apexprecision.io", "+1-512-555-0107", "Staff", dev2, None),
            ("EMP-0008", "Hannah Kim", "Assembly", "Robotics Line Operator", "hannah.kim@apexprecision.io", "+1-512-555-0108", "Staff", dev1, None),
        ]
        emp_ids = []
        for ecode, fname, dept, desig, email, phone, role_lbl, dev_id, uid in employees_seed:
            eid = conn.execute(
                """
                INSERT INTO employees (
                    employee_code, full_name, department, designation, email, phone,
                    assigned_role, branch_id, employment_status, authorized_device_id,
                    fingerprint_enrolled, face_enrolled, fingerprint_template_hash, face_template_hash,
                    user_id, joined_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, 1, 1, ?, ?, ?, ?, ?)
                """,
                (
                    ecode, fname, dept, desig, email, phone, role_lbl, b1_id, dev_id,
                    hash_biometric_template(ecode, "fingerprint"),
                    hash_biometric_template(ecode, "face"),
                    uid, "2024-03-15", now_iso,
                ),
            ).lastrowid
            emp_ids.append(eid)

        # Attendance records: yesterday (including 1 missing checkout + completed shifts) & today (on-time, late, absent, pending emergency exit)
        yesterday_str = (today - timedelta(days=1)).isoformat()
        conn.execute(
            """
            INSERT INTO attendance (employee_id, attendance_date, check_in_time, check_out_time, working_hours, status, fingerprint_verified, face_verified, verification_mode, device_id, notes, created_at, updated_at)
            VALUES (?, ?, '08:55:12', '17:42:08', 8.78, 'present', 1, 1, 'simulated_biometric', ?, 'Verified shift', ?, ?)
            """,
            (emp_ids[0], yesterday_str, dev1, yesterday_str + "T08:55:12", yesterday_str + "T17:42:08"),
        )
        conn.execute(
            """
            INSERT INTO attendance (employee_id, attendance_date, check_in_time, check_out_time, working_hours, status, fingerprint_verified, face_verified, verification_mode, device_id, notes, created_at, updated_at)
            VALUES (?, ?, '09:05:44', '', 0.0, 'present', 1, 1, 'simulated_biometric', ?, 'Missing check-out from yesterday shift', ?, ?)
            """,
            (emp_ids[6], yesterday_str, dev2, yesterday_str + "T09:05:44", yesterday_str + "T09:05:44"),
        )

        # Today's check-ins (leave EMP-0007 & EMP-0008 absent/pending check-in for realistic demo)
        today_att = [
            (emp_ids[0], "08:52:10", "present", dev1),
            (emp_ids[1], "09:04:19", "present", dev1),
            (emp_ids[2], "09:08:33", "present", dev1),
            (emp_ids[3], "09:28:45", "late", dev2),
            (emp_ids[4], "08:59:02", "present", dev1),
            (emp_ids[5], "09:01:15", "present", dev2),
        ]
        att_map = {}
        for eid, cin, st, dev_id in today_att:
            aid = conn.execute(
                """
                INSERT INTO attendance (employee_id, attendance_date, check_in_time, check_out_time, working_hours, status, fingerprint_verified, face_verified, verification_mode, device_id, notes, created_at, updated_at)
                VALUES (?, ?, ?, '', 0.0, ?, 1, 1, 'simulated_biometric', ?, 'Dual biometric verified', ?, ?)
                """,
                (eid, today_str, cin, st, dev_id, today_str + "T" + cin, today_str + "T" + cin),
            ).lastrowid
            att_map[eid] = aid

        # Pending emergency exit request for Priya Nair (EMP-0003)
        conn.execute(
            """
            INSERT INTO attendance_exceptions (employee_id, attendance_id, exception_type, reason, status, requested_at)
            VALUES (?, ?, 'emergency_exit', 'Urgent family medical clinic appointment — unable to wait until shift end', 'pending', ?)
            """,
            (emp_ids[2], att_map[emp_ids[2]], now_iso),
        )

        # 9. Orders & Delivery Tracking (includes exact today+2, today+1, today, overdue, delivered!)
        orders_seed = [
            ("ORD-2026-0001", "supplier_inbound", sup_ids[0], None, "Titan Robotics & Drives", "20x PLC Edge Controller X8", 20, 11200.0, (today - timedelta(days=3)).isoformat(), (today + timedelta(days=2)).isoformat(), "", "Dispatched", "Devon Brooks"),
            ("ORD-2026-0002", "supplier_inbound", sup_ids[1], None, "Vanguard Industrial Sensors", "50x Inductive Proximity Sensor M12", 50, 1100.0, (today - timedelta(days=4)).isoformat(), (today + timedelta(days=1)).isoformat(), "", "In Transit", "Devon Brooks"),
            ("ORD-2026-0003", "customer_outbound", None, cust_ids[0], "Solstice Robotics Inc.", "8x AC Servo Motor 1.5kW", 8, 3840.0, (today - timedelta(days=2)).isoformat(), today_str, "", "Processing", "Devon Brooks"),
            ("ORD-2026-0004", "supplier_inbound", sup_ids[1], None, "Vanguard Industrial Sensors", "15x Infrared Thermal Vision Module", 15, 2925.0, (today - timedelta(days=7)).isoformat(), (today - timedelta(days=2)).isoformat(), "", "In Transit", "Devon Brooks"),
            ("ORD-2026-0005", "supplier_inbound", sup_ids[4], None, "Meridian Packaging & Safety", "40x Heavy-Duty Pallet Strapping Roll", 40, 1080.0, (today - timedelta(days=1)).isoformat(), (today + timedelta(days=4)).isoformat(), "", "Order Placed", "Devon Brooks"),
            ("ORD-2026-0006", "customer_outbound", None, cust_ids[3], "Ironworks Fabrication LLC", "6x CNC Billet Gearbox Housing", 6, 1290.0, (today - timedelta(days=5)).isoformat(), (today - timedelta(days=1)).isoformat(), (today - timedelta(days=1)).isoformat(), "Delivered", "Devon Brooks"),
            ("ORD-2026-0007", "supplier_inbound", sup_ids[3], None, "VoltCore Power Systems", "12x DIN-Rail 24V 20A Power Supply", 12, 984.0, (today - timedelta(days=3)).isoformat(), today_str, "", "Out for Delivery", "Devon Brooks"),
        ]
        for ocode, otype, sid, cid, cname, psum, qty, val, odate, edate, adate, st, mgr in orders_seed:
            oid = conn.execute(
                """
                INSERT INTO orders (
                    order_code, order_type, supplier_id, customer_id, counterparty_name,
                    product_summary, total_quantity, total_value, order_date, expected_delivery_date,
                    actual_delivery_date, status, assigned_manager_id, assigned_manager_name,
                    confirmed_by_name, confirmed_at, confirmation_notes, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (
                    ocode, otype, sid, cid, cname, psum, qty, val, odate, edate, adate, st,
                    user_ids["delivery_manager"], mgr,
                    "Receiving Dock A" if st == "Delivered" else "",
                    adate + "T15:10:00" if st == "Delivered" else "",
                    "Signed & verified on dock" if st == "Delivered" else "",
                    now_iso, now_iso,
                ),
            ).lastrowid
            conn.execute(
                """
                INSERT INTO deliveries (order_id, event_type, status, message, delay_reason, recorded_by, created_at)
                VALUES (?, 'status_update', ?, ?, '', 'Devon Brooks', ?)
                """,
                (oid, st, f"Order logged with status {st}", now_iso),
            )

        log_activity(
            conn,
            user_id=user_ids["admin"],
            user_name="Elena Vance",
            role_name="Administrator",
            action="Initialized INDUSTRYX Operations Hub",
            entity_type="business",
            entity_id=str(biz_id),
            details="Seeded Apex Precision Industries Ltd. with live inventory, sales, HR biometric & supply chain data",
        )
        run_operational_scan(conn)
