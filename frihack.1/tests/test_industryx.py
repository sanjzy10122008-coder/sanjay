from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path


class ASGIClient:
    """Minimal zero-dependency ASGI 3.0 test client for FastAPI."""

    def __init__(self, app):
        self.app = app

    def request(self, method: str, path: str, body=None, token: str = ""):
        return asyncio.run(self._async_request(method, path, body=body, token=token))

    async def _async_request(self, method: str, path: str, body=None, token: str = ""):
        path_only, _, query_str = path.partition("?")
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        headers = [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw_body)).encode("ascii")),
        ]
        if token:
            headers.append((b"authorization", f"Bearer {token}".encode("utf-8")))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": path_only,
            "raw_path": path_only.encode("utf-8"),
            "query_string": query_str.encode("utf-8"),
            "headers": headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }

        sent_request = False
        done_event = asyncio.Event()
        status_code = 500
        resp_headers = {}
        chunks = []

        async def receive():
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            await done_event.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                for k, v in message.get("headers", []):
                    resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    done_event.set()

        await self.app(scope, receive, send)
        raw_resp = b"".join(chunks).decode("utf-8")
        ct = resp_headers.get("content-type", "")
        if "application/json" in ct and raw_resp:
            return status_code, json.loads(raw_resp)
        return status_code, raw_resp


class IndustryxE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmpdir.name) / "test_industryx.db"
        os.environ["INDUSTRYX_DB_PATH"] = str(cls.db_path)

        # Import after setting INDUSTRYX_DB_PATH
        import app.config as cfg
        cfg.DB_PATH = cls.db_path
        import app.database as db
        db.DB_PATH = cls.db_path

        from app.main import app, on_startup
        on_startup()
        cls.client = ASGIClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmpdir.cleanup()

    def _req(self, method: str, path: str, body=None, token: str = ""):
        return self.client.request(method, path, body=body, token=token)

    def _login(self, username: str, password: str) -> str:
        code, data = self._req("POST", "/api/auth/login", {"username": username, "password": password})
        self.assertEqual(code, 200, f"Login failed for {username}: {data}")
        return data["token"]

    def test_01_rbac_and_homepage(self):
        code, html = self._req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("INDUSTRYX", html)

        staff_tok = self._login("staff", "Staff@123")
        code, _ = self._req("GET", "/api/users", token=staff_tok)
        self.assertEqual(code, 403)

        billing_tok = self._login("billing", "Billing@123")
        code, _ = self._req("PUT", "/api/settings", {"settings": {"work_start_time": "09:00"}}, token=billing_tok)
        self.assertEqual(code, 403)

    def test_02_inventory_purchase_and_billing_sync(self):
        inv_tok = self._login("inventory", "Inventory@123")
        bill_tok = self._login("billing", "Billing@123")

        # 1. Add product with 20 units and reorder threshold 12
        code, p_res = self._req("POST", "/api/products", {
            "sku": "SKU-TEST-99",
            "name": "Precision Pneumatic Valve",
            "category": "Pneumatics",
            "unit": "unit",
            "unit_price": 120.0,
            "cost_price": 65.0,
            "reorder_threshold": 12,
            "initial_stock": 20,
            "supplier_id": 1,
        }, token=inv_tok)
        self.assertEqual(code, 200)
        pid = p_res["product"]["id"]
        self.assertEqual(p_res["product"]["available_quantity"], 20)

        # 2. Create & receive purchase order (+15 units -> 35)
        code, po_res = self._req("POST", "/api/purchases", {
            "supplier_id": 1,
            "product_id": pid,
            "quantity_ordered": 15,
            "unit_cost": 65.0,
            "receive_immediately": False,
        }, token=inv_tok)
        self.assertEqual(code, 200)
        po_id = po_res["purchase"]["id"]

        code, recv_res = self._req("POST", f"/api/purchases/{po_id}/receive", {"quantity_received": 15}, token=inv_tok)
        self.assertEqual(code, 200)
        self.assertEqual(recv_res["inventory_update"]["previous_qty"], 20)
        self.assertEqual(recv_res["inventory_update"]["updated_qty"], 35)

        # 3. Attempt oversell (40 > 35) -> must be blocked
        code, err = self._req("POST", "/api/sales", {
            "items": [{"product_id": pid, "quantity": 40}],
            "payment_method": "Card",
        }, token=bill_tok)
        self.assertEqual(code, 400)
        self.assertIn("Insufficient stock", str(err))

        # 4. Valid sale of 25 units -> 35 - 25 = 10 (<= threshold 12) -> low-stock alert triggers
        code, sale_res = self._req("POST", "/api/sales", {
            "customer_id": 1,
            "items": [{"product_id": pid, "quantity": 25}],
            "payment_method": "Wire Transfer",
        }, token=bill_tok)
        self.assertEqual(code, 200)
        self.assertTrue(sale_res["invoice"]["invoice_number"].startswith("INV-"))

        _, inv_list = self._req("GET", "/api/inventory?search=SKU-TEST-99", token=inv_tok)
        prod = inv_list["products"][0]
        self.assertEqual(prod["available_quantity"], 10)
        self.assertTrue(prod["is_low_stock"])

        _, notifs = self._req("GET", "/api/notifications?category=inventory", token=inv_tok)
        titles = [n["title"] for n in notifs["notifications"]]
        self.assertTrue(any("SKU-TEST-99" in t for t in titles))

    def test_03_biometric_attendance_and_emergency_exit(self):
        staff_tok = self._login("staff", "Staff@123")
        mgr_tok = self._login("manager", "Manager@123")

        # 1. Privacy check: raw hashes must never appear
        code, emp_res = self._req("GET", "/api/employees", token=mgr_tok)
        self.assertEqual(code, 200)
        emp8 = [e for e in emp_res["employees"] if e["employee_code"] == "EMP-0008"][0]
        self.assertNotIn("fingerprint_template_hash", emp8)
        self.assertNotIn("face_template_hash", emp8)

        # 2. Unverified check-in must be rejected
        code, _ = self._req("POST", "/api/attendance/check-in", {
            "employee_id": emp8["id"],
            "biometric_token": "forged.token",
        }, token=staff_tok)
        self.assertEqual(code, 403)

        # 3. Incomplete biometric (face=False) must be rejected
        code, _ = self._req("POST", "/api/attendance/biometric-verify", {
            "employee_id": emp8["id"],
            "device_id": emp8["authorized_device_id"],
            "action": "check_in",
            "fingerprint_verified": True,
            "face_verified": False,
        }, token=staff_tok)
        self.assertEqual(code, 403)

        # 4. Complete dual biometric check-in & check-out
        code, v_in = self._req("POST", "/api/attendance/biometric-verify", {
            "employee_id": emp8["id"],
            "device_id": emp8["authorized_device_id"],
            "action": "check_in",
            "fingerprint_verified": True,
            "face_verified": True,
        }, token=staff_tok)
        self.assertEqual(code, 200)
        code, ci_res = self._req("POST", "/api/attendance/check-in", {
            "employee_id": emp8["id"],
            "biometric_token": v_in["biometric_token"],
        }, token=staff_tok)
        self.assertEqual(code, 200)
        self.assertEqual(ci_res["employee_name"], emp8["full_name"])

        code, v_out = self._req("POST", "/api/attendance/biometric-verify", {
            "employee_id": emp8["id"],
            "device_id": emp8["authorized_device_id"],
            "action": "check_out",
            "fingerprint_verified": True,
            "face_verified": True,
        }, token=staff_tok)
        self.assertEqual(code, 200)
        code, co_res = self._req("POST", "/api/attendance/check-out", {
            "employee_id": emp8["id"],
            "biometric_token": v_out["biometric_token"],
        }, token=staff_tok)
        self.assertEqual(code, 200)
        self.assertIn("working_hours", co_res)

        # 5. Emergency exit workflow: staff requests -> staff cannot approve -> manager approves
        code, ex_res = self._req("POST", "/api/attendance/emergency-exit", {
            "employee_id": emp8["id"],
            "reason": "Sudden urgent family hospital emergency",
        }, token=staff_tok)
        self.assertEqual(code, 200)
        ex_id = ex_res["exception"]["id"]
        self.assertEqual(ex_res["exception"]["status"], "pending")

        code, _ = self._req("POST", f"/api/attendance/exceptions/{ex_id}/review", {
            "decision": "approved",
        }, token=staff_tok)
        self.assertEqual(code, 403)

        code, rev_res = self._req("POST", f"/api/attendance/exceptions/{ex_id}/review", {
            "decision": "approved",
            "manager_notes": "Approved for immediate departure",
        }, token=mgr_tok)
        self.assertEqual(code, 200)
        self.assertEqual(rev_res["exception"]["status"], "approved")
        self.assertEqual(rev_res["exception"]["reviewed_by_name"], "Marcus Thorne")

    def test_04_delivery_reminders_delay_guard_and_confirmation(self):
        del_tok = self._login("delivery", "Delivery@123")
        code, del_data = self._req("GET", "/api/deliveries", token=del_tok)
        self.assertEqual(code, 200)

        # 2-day advance reminder bucket must contain ORD-2026-0001 (today + 2 days)
        within_codes = [o["order_code"] for o in del_data["buckets"]["within_two_days"]]
        self.assertIn("ORD-2026-0001", within_codes)

        # Overdue ORD-2026-0004 must be auto-escalated to Delayed
        delayed_codes = [o["order_code"] for o in del_data["buckets"]["delayed"]]
        self.assertIn("ORD-2026-0004", delayed_codes)

        # Attempting to set Delivered via status endpoint must be blocked
        ord1 = [o for o in del_data["orders"] if o["order_code"] == "ORD-2026-0001"][0]
        code, _ = self._req("PUT", f"/api/orders/{ord1['id']}/status", {"status": "Delivered"}, token=del_tok)
        self.assertEqual(code, 400)

        # Authorized delivery confirmation succeeds
        code, conf = self._req("POST", f"/api/orders/{ord1['id']}/confirm-delivery", {
            "confirmed_by_name": "Devon Brooks",
            "confirmation_notes": "Receiving bay verified 20 units intact",
        }, token=del_tok)
        self.assertEqual(code, 200)
        self.assertEqual(conf["order"]["status"], "Delivered")

    def test_05_overview_analytics_insights_and_csv(self):
        admin_tok = self._login("admin", "Admin@123")
        code, ov = self._req("GET", "/api/dashboard/overview", token=admin_tok)
        self.assertEqual(code, 200)
        self.assertGreater(ov["kpis"]["total_products"], 0)
        self.assertGreater(ov["kpis"]["today_sales"], 0)

        code, ins = self._req("GET", "/api/insights", token=admin_tok)
        self.assertEqual(code, 200)
        self.assertGreater(len(ins["insights"]), 0)

        code, csv_text = self._req("GET", "/api/reports/export?report_type=inventory", token=admin_tok)
        self.assertEqual(code, 200)
        self.assertIn("SKU-TEST-99", csv_text)

    def test_06_business_crm_and_persistence(self):
        admin_tok = self._login("admin", "Admin@123")
        mgr_tok = self._login("manager", "Manager@123")

        # Create branch
        code, br = self._req("POST", "/api/branches", {
            "name": "West Coast Hub",
            "code": "BR-WEST",
            "location": "San Jose, CA",
            "phone": "+1-408-555-0111",
            "manager_name": "Elena Vance",
        }, token=admin_tok)
        self.assertEqual(code, 200)
        self.assertEqual(br["branch"]["code"], "BR-WEST")

        # Register CRM customer + log enquiry
        code, cu = self._req("POST", "/api/customers", {
            "name": "Vortex Robotics",
            "phone": "+1-512-555-0999",
            "company": "Vortex Robotics Inc.",
            "status": "lead",
            "lead_stage": "qualified",
            "next_follow_up_at": "2026-12-20",
            "follow_up_notes": "Send bulk servo quote",
        }, token=mgr_tok)
        self.assertEqual(code, 200)
        cid = cu["customer"]["id"]

        code, ix = self._req("POST", f"/api/customers/{cid}/interactions", {
            "interaction_type": "enquiry",
            "summary": "Requested quote for 30 servo drives",
            "completed": False,
        }, token=mgr_tok)
        self.assertEqual(code, 200)

        # Verify persisted across fresh ASGI client instance
        from app.main import app as reloaded_app
        fresh_client = ASGIClient(reloaded_app)
        code, cust_detail = fresh_client.request("GET", f"/api/customers/{cid}", token=mgr_tok)
        self.assertEqual(code, 200)
        self.assertEqual(cust_detail["customer"]["name"], "Vortex Robotics")
        self.assertEqual(len(cust_detail["interactions"]), 1)


if __name__ == "__main__":
    unittest.main()
