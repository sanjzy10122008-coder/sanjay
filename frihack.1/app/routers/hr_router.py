from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user, hash_biometric_template, require_permission
from app.config import SECRET_KEY
from app.database import db_session, log_activity, row_to_dict, rows_to_dicts, utc_now_iso
from app.events import event_bus
from app.intelligence import run_operational_scan

router = APIRouter(prefix="/api", tags=["hr"])

SAFE_EMPLOYEE_COLS = """
    e.id, e.employee_code, e.full_name, e.department, e.designation,
    e.email, e.phone, e.assigned_role, e.branch_id, e.employment_status,
    e.authorized_device_id, e.fingerprint_enrolled, e.face_enrolled,
    e.user_id, e.joined_at, e.created_at,
    d.name AS device_name, d.device_code, d.integration_mode AS device_mode, d.status AS device_status,
    b.name AS branch_name
"""


class EmployeeCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2)
    department: str
    designation: str
    email: str
    phone: str
    assigned_role: str = "Staff"
    branch_id: Optional[int] = None
    employment_status: str = "active"
    authorized_device_id: Optional[int] = None
    fingerprint_enrolled: bool = True
    face_enrolled: bool = True


class EmployeeUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    department: Optional[str] = None
    designation: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    assigned_role: Optional[str] = None
    employment_status: Optional[str] = None
    authorized_device_id: Optional[int] = None
    fingerprint_enrolled: Optional[bool] = None
    face_enrolled: Optional[bool] = None


class BiometricVerifyRequest(BaseModel):
    employee_id: int
    device_id: int
    action: str = Field(..., pattern="^(check_in|check_out)$")
    fingerprint_verified: bool
    face_verified: bool
    simulation_mode: bool = True


class CheckInOutRequest(BaseModel):
    employee_id: int
    biometric_token: str


class EmergencyExitRequest(BaseModel):
    employee_id: int
    reason: str = Field(..., min_length=5)


class ExceptionReviewRequest(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    manager_notes: Optional[str] = ""


class HardwareDeviceEventRequest(BaseModel):
    device_code: str
    employee_code: str
    action: str = Field(..., pattern="^(check_in|check_out)$")
    fingerprint_match_score: float = Field(..., ge=0.0, le=1.0)
    face_match_score: float = Field(..., ge=0.0, le=1.0)
    hardware_signature: str = ""


def _sign_bio_token(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_bio_token(token: str, expected_emp_id: int, expected_action: str) -> Dict[str, Any]:
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ValueError("Bad signature")
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if data.get("exp", 0) < int(time.time()):
            raise ValueError("Token expired")
        if data.get("employee_id") != expected_emp_id or data.get("action") != expected_action:
            raise ValueError("Token mismatch")
        if not (data.get("fingerprint_verified") and data.get("face_verified")):
            raise ValueError("Dual biometric verification incomplete")
        return data
    except Exception as exc:
        raise HTTPException(
            status_code=403,
            detail=f"Biometric verification required before {expected_action.replace('_', '-')}: {exc}",
        )


def _compute_hours(check_in_hhmm: str, check_out_hhmm: str) -> float:
    try:
        t1 = datetime.strptime(check_in_hhmm[:5], "%H:%M")
        t2 = datetime.strptime(check_out_hhmm[:5], "%H:%M")
        diff = (t2 - t1).total_seconds() / 3600.0
        return round(max(diff, 0.0), 2)
    except Exception:
        return 0.0


@router.get("/employees")
def list_employees(user: Dict[str, Any] = Depends(require_permission("employees:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        employees = rows_to_dicts(
            conn.execute(
                f"""
                SELECT {SAFE_EMPLOYEE_COLS}
                FROM employees e
                LEFT JOIN biometric_devices d ON d.id = e.authorized_device_id
                LEFT JOIN branches b ON b.id = e.branch_id
                ORDER BY e.id ASC
                """
            ).fetchall()
        )
        devices = rows_to_dicts(conn.execute("SELECT * FROM biometric_devices ORDER BY id").fetchall())
        return {"employees": employees, "devices": devices}


@router.post("/employees")
def create_employee(payload: EmployeeCreateRequest, user: Dict[str, Any] = Depends(require_permission("employees:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM employees").fetchone()["c"] + 1
        code = f"EMP-{cnt:04d}"
        branch_id = payload.branch_id or user.get("branch_id")
        if not branch_id:
            br = conn.execute("SELECT id FROM branches ORDER BY is_headquarters DESC, id ASC LIMIT 1").fetchone()
            branch_id = br["id"] if br else None

        device_id = payload.authorized_device_id
        if not device_id:
            dev = conn.execute("SELECT id FROM biometric_devices ORDER BY id LIMIT 1").fetchone()
            device_id = dev["id"] if dev else None

        fp_hash = hash_biometric_template(code, "fingerprint")
        face_hash = hash_biometric_template(code, "face")

        cur = conn.execute(
            """
            INSERT INTO employees (
                employee_code, full_name, department, designation, email, phone,
                assigned_role, branch_id, employment_status, authorized_device_id,
                fingerprint_enrolled, face_enrolled, fingerprint_template_hash, face_template_hash,
                joined_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code, payload.full_name.strip(), payload.department.strip(), payload.designation.strip(),
                payload.email.strip(), payload.phone.strip(), payload.assigned_role, branch_id,
                payload.employment_status, device_id,
                1 if payload.fingerprint_enrolled else 0, 1 if payload.face_enrolled else 0,
                fp_hash, face_hash, today_str, now_iso,
            ),
        )
        eid = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Registered employee",
            entity_type="employee",
            entity_id=str(eid),
            details=f"{code} - {payload.full_name} ({payload.department})",
        )
        run_operational_scan(conn)
        created = row_to_dict(
            conn.execute(
                f"""
                SELECT {SAFE_EMPLOYEE_COLS}
                FROM employees e
                LEFT JOIN biometric_devices d ON d.id = e.authorized_device_id
                LEFT JOIN branches b ON b.id = e.branch_id
                WHERE e.id = ?
                """,
                (eid,),
            ).fetchone()
        )
    event_bus.publish("employees_updated", {"employee_id": eid})
    return {"employee": created}


@router.put("/employees/{employee_id}")
def update_employee(employee_id: int, payload: EmployeeUpdateRequest, user: Dict[str, Any] = Depends(require_permission("employees:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Employee not found")
        conn.execute(
            """
            UPDATE employees
            SET full_name = ?, department = ?, designation = ?, email = ?, phone = ?,
                assigned_role = ?, employment_status = ?, authorized_device_id = ?,
                fingerprint_enrolled = ?, face_enrolled = ?
            WHERE id = ?
            """,
            (
                payload.full_name or existing["full_name"],
                payload.department or existing["department"],
                payload.designation or existing["designation"],
                payload.email or existing["email"],
                payload.phone or existing["phone"],
                payload.assigned_role or existing["assigned_role"],
                payload.employment_status or existing["employment_status"],
                payload.authorized_device_id if payload.authorized_device_id is not None else existing["authorized_device_id"],
                (1 if payload.fingerprint_enrolled else 0) if payload.fingerprint_enrolled is not None else existing["fingerprint_enrolled"],
                (1 if payload.face_enrolled else 0) if payload.face_enrolled is not None else existing["face_enrolled"],
                employee_id,
            ),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated employee profile",
            entity_type="employee",
            entity_id=str(employee_id),
            details=existing["employee_code"],
        )
        run_operational_scan(conn)
        updated = row_to_dict(
            conn.execute(
                f"""
                SELECT {SAFE_EMPLOYEE_COLS}
                FROM employees e
                LEFT JOIN biometric_devices d ON d.id = e.authorized_device_id
                LEFT JOIN branches b ON b.id = e.branch_id
                WHERE e.id = ?
                """,
                (employee_id,),
            ).fetchone()
        )
    event_bus.publish("employees_updated", {"employee_id": employee_id})
    return {"employee": updated}


@router.get("/attendance")
def get_attendance_dashboard(
    period: str = "daily",
    user: Dict[str, Any] = Depends(require_permission("attendance:read")),
) -> Dict[str, Any]:
    today = datetime.now().date()
    today_str = today.isoformat()
    if period == "weekly":
        start_date = (today - timedelta(days=6)).isoformat()
    elif period == "monthly":
        start_date = (today - timedelta(days=29)).isoformat()
    else:
        start_date = today_str

    with db_session() as conn:
        employees = rows_to_dicts(
            conn.execute(
                f"""
                SELECT {SAFE_EMPLOYEE_COLS}
                FROM employees e
                LEFT JOIN biometric_devices d ON d.id = e.authorized_device_id
                LEFT JOIN branches b ON b.id = e.branch_id
                WHERE e.employment_status = 'active'
                ORDER BY e.id ASC
                """
            ).fetchall()
        )
        today_records = rows_to_dicts(
            conn.execute(
                """
                SELECT a.*, e.employee_code, e.full_name, e.department, e.designation,
                       d.name AS device_name, d.device_code
                FROM attendance a
                JOIN employees e ON e.id = a.employee_id
                LEFT JOIN biometric_devices d ON d.id = a.device_id
                WHERE a.attendance_date = ?
                ORDER BY a.check_in_time DESC
                """,
                (today_str,),
            ).fetchall()
        )
        history_records = rows_to_dicts(
            conn.execute(
                """
                SELECT a.*, e.employee_code, e.full_name, e.department, e.designation,
                       d.name AS device_name, d.device_code
                FROM attendance a
                JOIN employees e ON e.id = a.employee_id
                LEFT JOIN biometric_devices d ON d.id = a.device_id
                WHERE a.attendance_date >= ?
                ORDER BY a.attendance_date DESC, a.id DESC
                """,
                (start_date,),
            ).fetchall()
        )
        exceptions = rows_to_dicts(
            conn.execute(
                """
                SELECT ax.*, e.employee_code, e.full_name, e.department
                FROM attendance_exceptions ax
                JOIN employees e ON e.id = ax.employee_id
                ORDER BY CASE ax.status WHEN 'pending' THEN 0 ELSE 1 END, ax.id DESC
                """
            ).fetchall()
        )
        devices = rows_to_dicts(conn.execute("SELECT * FROM biometric_devices ORDER BY id").fetchall())

        present_ids = {r["employee_id"] for r in today_records if r["check_in_time"]}
        absent_employees = [e for e in employees if e["id"] not in present_ids]
        late_arrivals = [r for r in today_records if r["status"] == "late"]
        early_departures = [r for r in history_records if r["status"] == "early_departure"]
        missing_checkouts = rows_to_dicts(
            conn.execute(
                """
                SELECT a.*, e.employee_code, e.full_name, e.department
                FROM attendance a
                JOIN employees e ON e.id = a.employee_id
                WHERE a.attendance_date < ? AND a.check_in_time != ''
                  AND (a.check_out_time IS NULL OR a.check_out_time = '')
                  AND a.status != 'emergency_exit'
                ORDER BY a.attendance_date DESC
                """,
                (today_str,),
            ).fetchall()
        )

    return {
        "period": period,
        "today": today_str,
        "summary": {
            "total_active": len(employees),
            "present": len(present_ids),
            "absent": len(absent_employees),
            "late": len(late_arrivals),
            "early_departures": len(early_departures),
            "missing_checkouts": len(missing_checkouts),
            "pending_emergencies": len([x for x in exceptions if x["status"] == "pending"]),
        },
        "employees": employees,
        "today_records": today_records,
        "absent_employees": absent_employees,
        "missing_checkouts": missing_checkouts,
        "history": history_records,
        "exceptions": exceptions,
        "devices": devices,
    }


@router.post("/attendance/biometric-verify")
def biometric_verify(payload: BiometricVerifyRequest, user: Dict[str, Any] = Depends(require_permission("attendance:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        emp = conn.execute("SELECT * FROM employees WHERE id = ?", (payload.employee_id,)).fetchone()
        if not emp or emp["employment_status"] != "active":
            raise HTTPException(status_code=404, detail="Active employee not found")
        device = conn.execute("SELECT * FROM biometric_devices WHERE id = ?", (payload.device_id,)).fetchone()
        if not device or device["status"] != "online":
            raise HTTPException(status_code=400, detail="Selected biometric device is offline or not registered")
        if emp["authorized_device_id"] and emp["authorized_device_id"] != payload.device_id:
            raise HTTPException(
                status_code=403,
                detail=f"Employee {emp['employee_code']} is not authorized on device {device['device_code']}",
            )
        if not emp["fingerprint_enrolled"] or not emp["face_enrolled"]:
            raise HTTPException(status_code=400, detail="Employee biometric templates are not enrolled")
        if not (payload.fingerprint_verified and payload.face_verified):
            raise HTTPException(status_code=403, detail="Both fingerprint and face verification must succeed")

        # Validate template digest integrity without exposing raw biometric data
        expected_fp = hash_biometric_template(emp["employee_code"], "fingerprint")
        expected_face = hash_biometric_template(emp["employee_code"], "face")
        if not (
            hmac.compare_digest(emp["fingerprint_template_hash"], expected_fp)
            and hmac.compare_digest(emp["face_template_hash"], expected_face)
        ):
            raise HTTPException(status_code=403, detail="Biometric template digest mismatch")

        mode = "simulated_biometric" if (payload.simulation_mode or device["integration_mode"] == "simulated") else "hardware_device"
        token = _sign_bio_token({
            "employee_id": emp["id"],
            "employee_code": emp["employee_code"],
            "device_id": device["id"],
            "action": payload.action,
            "fingerprint_verified": True,
            "face_verified": True,
            "mode": mode,
            "exp": int(time.time()) + 300,
        })
        return {
            "verified": True,
            "biometric_token": token,
            "verification_mode": mode,
            "employee_name": emp["full_name"],
            "device_name": device["name"],
            "simulated": mode == "simulated_biometric",
        }


@router.post("/attendance/check-in")
def check_in(payload: CheckInOutRequest, user: Dict[str, Any] = Depends(require_permission("attendance:write"))) -> Dict[str, Any]:
    bio = _verify_bio_token(payload.biometric_token, payload.employee_id, "check_in")
    now = datetime.now()
    today_str = now.date().isoformat()
    time_str = now.strftime("%H:%M:%S")
    now_iso = utc_now_iso()

    with db_session() as conn:
        emp = conn.execute("SELECT id, employee_code, full_name FROM employees WHERE id = ?", (payload.employee_id,)).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Employee not found")
        existing = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = ? AND attendance_date = ?",
            (payload.employee_id, today_str),
        ).fetchone()
        if existing and existing["check_in_time"]:
            raise HTTPException(status_code=400, detail=f"{emp['full_name']} already checked in today at {existing['check_in_time']}")

        start_row = conn.execute("SELECT value FROM system_settings WHERE key = 'work_start_time'").fetchone()
        cutoff = start_row["value"] if start_row else "09:15"
        status_val = "late" if time_str[:5] > cutoff else "present"

        cur = conn.execute(
            """
            INSERT INTO attendance (
                employee_id, attendance_date, check_in_time, check_out_time, working_hours,
                status, fingerprint_verified, face_verified, verification_mode, device_id,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, '', 0.0, ?, 1, 1, ?, ?, ?, ?, ?)
            """,
            (
                payload.employee_id, today_str, time_str, status_val,
                bio["mode"], bio["device_id"],
                f"Verified via {bio['mode']}", now_iso, now_iso,
            ),
        )
        att_id = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Biometric check-in",
            entity_type="attendance",
            entity_id=str(att_id),
            details=f"{emp['employee_code']} - {emp['full_name']} at {time_str} ({status_val}, {bio['mode']})",
        )
        run_operational_scan(conn)
        rec = row_to_dict(conn.execute("SELECT * FROM attendance WHERE id = ?", (att_id,)).fetchone())
    event_bus.publish("attendance_updated", {"employee_id": payload.employee_id, "action": "check_in"})
    return {"attendance": rec, "employee_name": emp["full_name"], "check_in_time": time_str}


@router.post("/attendance/check-out")
def check_out(payload: CheckInOutRequest, user: Dict[str, Any] = Depends(require_permission("attendance:write"))) -> Dict[str, Any]:
    bio = _verify_bio_token(payload.biometric_token, payload.employee_id, "check_out")
    now = datetime.now()
    today_str = now.date().isoformat()
    time_str = now.strftime("%H:%M:%S")
    now_iso = utc_now_iso()

    with db_session() as conn:
        emp = conn.execute("SELECT id, employee_code, full_name FROM employees WHERE id = ?", (payload.employee_id,)).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Employee not found")
        att = conn.execute(
            "SELECT * FROM attendance WHERE employee_id = ? AND attendance_date = ?",
            (payload.employee_id, today_str),
        ).fetchone()
        if not att or not att["check_in_time"]:
            raise HTTPException(status_code=400, detail="No check-in record found for today. Check in first.")
        if att["check_out_time"]:
            raise HTTPException(status_code=400, detail=f"Already checked out today at {att['check_out_time']}")

        hours = _compute_hours(att["check_in_time"], time_str)
        end_row = conn.execute("SELECT value FROM system_settings WHERE key = 'work_end_time'").fetchone()
        end_cutoff = end_row["value"] if end_row else "17:30"
        new_status = att["status"]
        if time_str[:5] < end_cutoff and att["status"] == "present":
            new_status = "early_departure"

        conn.execute(
            """
            UPDATE attendance
            SET check_out_time = ?, working_hours = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (time_str, hours, new_status, now_iso, att["id"]),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Biometric check-out",
            entity_type="attendance",
            entity_id=str(att["id"]),
            details=f"{emp['employee_code']} - {emp['full_name']} out at {time_str} ({hours} hrs)",
        )
        run_operational_scan(conn)
        rec = row_to_dict(conn.execute("SELECT * FROM attendance WHERE id = ?", (att["id"],)).fetchone())
    event_bus.publish("attendance_updated", {"employee_id": payload.employee_id, "action": "check_out"})
    return {"attendance": rec, "employee_name": emp["full_name"], "check_out_time": time_str, "working_hours": hours}


@router.post("/attendance/emergency-exit")
def request_emergency_exit(payload: EmergencyExitRequest, user: Dict[str, Any] = Depends(require_permission("attendance:write"))) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    today_str = datetime.now().date().isoformat()
    with db_session() as conn:
        emp = conn.execute("SELECT id, employee_code, full_name FROM employees WHERE id = ?", (payload.employee_id,)).fetchone()
        if not emp:
            raise HTTPException(status_code=404, detail="Employee not found")
        att = conn.execute(
            "SELECT id FROM attendance WHERE employee_id = ? AND attendance_date = ?",
            (payload.employee_id, today_str),
        ).fetchone()
        cur = conn.execute(
            """
            INSERT INTO attendance_exceptions (employee_id, attendance_id, exception_type, reason, status, requested_at)
            VALUES (?, ?, 'emergency_exit', ?, 'pending', ?)
            """,
            (payload.employee_id, att["id"] if att else None, payload.reason.strip(), now_iso),
        )
        ex_id = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Submitted emergency exit request",
            entity_type="attendance_exception",
            entity_id=str(ex_id),
            details=f"{emp['employee_code']} - {emp['full_name']}: {payload.reason.strip()}",
        )
        run_operational_scan(conn)
        created = row_to_dict(conn.execute("SELECT * FROM attendance_exceptions WHERE id = ?", (ex_id,)).fetchone())
    event_bus.publish("attendance_updated", {"exception_id": ex_id})
    return {"exception": created}


@router.post("/attendance/exceptions/{exception_id}/review")
def review_emergency_exit(
    exception_id: int,
    payload: ExceptionReviewRequest,
    user: Dict[str, Any] = Depends(require_permission("attendance:approve")),
) -> Dict[str, Any]:
    now = datetime.now()
    now_iso = utc_now_iso()
    today_str = now.date().isoformat()
    time_str = now.strftime("%H:%M:%S")

    with db_session() as conn:
        exc = conn.execute("SELECT * FROM attendance_exceptions WHERE id = ?", (exception_id,)).fetchone()
        if not exc:
            raise HTTPException(status_code=404, detail="Exception request not found")
        if exc["status"] != "pending":
            raise HTTPException(status_code=400, detail=f"Request already {exc['status']}")

        emp = conn.execute("SELECT id, employee_code, full_name FROM employees WHERE id = ?", (exc["employee_id"],)).fetchone()
        conn.execute(
            """
            UPDATE attendance_exceptions
            SET status = ?, reviewed_by_id = ?, reviewed_by_name = ?, reviewed_at = ?, manager_notes = ?
            WHERE id = ?
            """,
            (payload.decision, user["id"], user["full_name"], now_iso, payload.manager_notes or "", exception_id),
        )

        if payload.decision == "approved":
            att = None
            if exc["attendance_id"]:
                att = conn.execute("SELECT * FROM attendance WHERE id = ?", (exc["attendance_id"],)).fetchone()
            if not att:
                att = conn.execute(
                    "SELECT * FROM attendance WHERE employee_id = ? AND attendance_date = ?",
                    (exc["employee_id"], today_str),
                ).fetchone()
            if att:
                hours = _compute_hours(att["check_in_time"], time_str) if att["check_in_time"] else 0.0
                conn.execute(
                    """
                    UPDATE attendance
                    SET check_out_time = ?, working_hours = ?, status = 'emergency_exit',
                        verification_mode = 'manager_exception',
                        notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (time_str, hours, f"Emergency exit approved by {user['full_name']}: {exc['reason']}", now_iso, att["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO attendance (
                        employee_id, attendance_date, check_in_time, check_out_time, working_hours,
                        status, fingerprint_verified, face_verified, verification_mode, notes, created_at, updated_at
                    ) VALUES (?, ?, '', ?, 0.0, 'emergency_exit', 0, 0, 'manager_exception', ?, ?, ?)
                    """,
                    (
                        exc["employee_id"], today_str, time_str,
                        f"Emergency exit approved by {user['full_name']}: {exc['reason']}", now_iso, now_iso,
                    ),
                )

        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action=f"{payload.decision.title()} emergency exit",
            entity_type="attendance_exception",
            entity_id=str(exception_id),
            details=f"{emp['employee_code']} - {emp['full_name']} | Manager: {user['full_name']} | Reason: {exc['reason']}",
        )
        run_operational_scan(conn)
        updated = row_to_dict(conn.execute("SELECT * FROM attendance_exceptions WHERE id = ?", (exception_id,)).fetchone())
    event_bus.publish("attendance_updated", {"exception_id": exception_id, "decision": payload.decision})
    return {"exception": updated}


@router.post("/biometric/device-event")
def hardware_device_webhook(payload: HardwareDeviceEventRequest, user: Dict[str, Any] = Depends(require_permission("attendance:write"))) -> Dict[str, Any]:
    """Documented device integration endpoint for compatible fingerprint + face recognition terminals."""
    if payload.fingerprint_match_score < 0.85 or payload.face_match_score < 0.85:
        raise HTTPException(status_code=403, detail="Biometric match threshold (>= 0.85) not met")
    with db_session() as conn:
        dev = conn.execute("SELECT * FROM biometric_devices WHERE device_code = ?", (payload.device_code,)).fetchone()
        emp = conn.execute("SELECT * FROM employees WHERE employee_code = ?", (payload.employee_code,)).fetchone()
        if not dev or not emp:
            raise HTTPException(status_code=404, detail="Device or employee not found")
        conn.execute("UPDATE biometric_devices SET last_heartbeat = ? WHERE id = ?", (utc_now_iso(), dev["id"]))
        token = _sign_bio_token({
            "employee_id": emp["id"],
            "employee_code": emp["employee_code"],
            "device_id": dev["id"],
            "action": payload.action,
            "fingerprint_verified": True,
            "face_verified": True,
            "mode": "hardware_device",
            "exp": int(time.time()) + 300,
        })
    return {"accepted": True, "biometric_token": token, "employee_id": emp["id"], "device_id": dev["id"]}
