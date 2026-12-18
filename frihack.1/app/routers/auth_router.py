from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.auth import (
    ROLE_DEFINITIONS,
    create_access_token,
    get_current_user,
    hash_password,
    load_user_by_id,
    require_permission,
    verify_password,
)
from app.database import db_session, log_activity, rows_to_dicts, utc_now_iso
from app.events import event_bus

router = APIRouter(prefix="/api", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterBusinessRequest(BaseModel):
    business_name: str = Field(..., min_length=2)
    industry_type: str = Field(..., min_length=2)
    location: str = Field(..., min_length=2)
    contact_email: str
    contact_phone: str
    registration_number: str
    admin_full_name: str = Field(..., min_length=2)
    admin_username: str = Field(..., min_length=3)
    admin_email: str
    admin_password: str = Field(..., min_length=6)


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3)
    full_name: str = Field(..., min_length=2)
    email: str
    password: str = Field(..., min_length=6)
    role_slug: str
    branch_id: Optional[int] = None


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    role_slug: Optional[str] = None
    branch_id: Optional[int] = None
    status: Optional[str] = None
    password: Optional[str] = None


@router.post("/auth/login")
def login(payload: LoginRequest, response: Response) -> Dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT u.*, r.slug AS role_slug, r.name AS role_name
            FROM users u
            JOIN roles r ON r.id = u.role_id
            WHERE lower(u.username) = lower(?) OR lower(u.email) = lower(?)
            """,
            (payload.username.strip(), payload.username.strip()),
        ).fetchone()

        if not row or not verify_password(payload.password, row["password_hash"], row["password_salt"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
        if row["status"] != "active":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled")

        now_iso = utc_now_iso()
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso, row["id"]))
        log_activity(
            conn,
            user_id=row["id"],
            user_name=row["full_name"],
            role_name=row["role_name"],
            action="User signed in",
            entity_type="user",
            entity_id=str(row["id"]),
            details=f"Authenticated as {row['role_name']}",
        )
        token = create_access_token(row["id"], row["username"], row["role_slug"])

    user_info = load_user_by_id(row["id"])
    response.set_cookie(
        key="industryx_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 24 * 7,
    )
    return {"token": token, "user": user_info}


@router.post("/auth/logout")
def logout(response: Response, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with db_session() as conn:
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="User signed out",
            entity_type="user",
            entity_id=str(user["id"]),
        )
    response.delete_cookie("industryx_token")
    return {"ok": True}


@router.post("/auth/register-business")
def register_business(payload: RegisterBusinessRequest, response: Response) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    with db_session() as conn:
        dup = conn.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?) OR lower(email) = lower(?)",
            (payload.admin_username.strip(), payload.admin_email.strip()),
        ).fetchone()
        if dup:
            raise HTTPException(status_code=400, detail="Username or email already registered")

        cur = conn.execute(
            """
            INSERT INTO businesses (
                name, logo_svg, industry_type, location, contact_email, contact_phone,
                website, operating_hours, operating_details, registration_number,
                tax_id, currency, tax_rate, created_at, updated_at
            ) VALUES (?, '', ?, ?, ?, ?, '', 'Mon-Sat 09:00 - 18:00', 'Primary registered operations unit', ?, '', 'USD', 8.5, ?, ?)
            """,
            (
                payload.business_name.strip(),
                payload.industry_type.strip(),
                payload.location.strip(),
                payload.contact_email.strip(),
                payload.contact_phone.strip(),
                payload.registration_number.strip(),
                now_iso,
                now_iso,
            ),
        )
        biz_id = cur.lastrowid

        br_cur = conn.execute(
            """
            INSERT INTO branches (business_id, name, code, location, phone, manager_name, is_headquarters, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, 'active', ?)
            """,
            (
                biz_id,
                f"{payload.business_name.strip()} — Headquarters",
                f"HQ-{biz_id:03d}",
                payload.location.strip(),
                payload.contact_phone.strip(),
                payload.admin_full_name.strip(),
                now_iso,
            ),
        )
        branch_id = br_cur.lastrowid

        role_row = conn.execute("SELECT id FROM roles WHERE slug = 'admin'").fetchone()
        pw_hash, pw_salt = hash_password(payload.admin_password)
        u_cur = conn.execute(
            """
            INSERT INTO users (business_id, branch_id, role_id, username, full_name, email, password_hash, password_salt, status, last_login_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                biz_id, branch_id, role_row["id"],
                payload.admin_username.strip(), payload.admin_full_name.strip(),
                payload.admin_email.strip(), pw_hash, pw_salt, now_iso, now_iso,
            ),
        )
        uid = u_cur.lastrowid
        log_activity(
            conn,
            user_id=uid,
            user_name=payload.admin_full_name.strip(),
            role_name="Administrator",
            action="Registered new business & admin account",
            entity_type="business",
            entity_id=str(biz_id),
            details=payload.business_name.strip(),
        )
        token = create_access_token(uid, payload.admin_username.strip(), "admin")

    user_info = load_user_by_id(uid)
    response.set_cookie(key="industryx_token", value=token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
    event_bus.publish("business_updated", {"business_id": biz_id})
    return {"token": token, "user": user_info, "business_id": biz_id}


@router.get("/auth/me")
def get_me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return {"user": user}


@router.get("/roles")
def list_roles(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    with db_session() as conn:
        rows = rows_to_dicts(conn.execute("SELECT id, name, slug, description, permissions_json FROM roles ORDER BY id").fetchall())
        for r in rows:
            pdata = json.loads(r.pop("permissions_json") or "{}")
            r["permissions"] = pdata.get("permissions", [])
            r["modules"] = pdata.get("modules", [])
        return {"roles": rows}


@router.get("/users")
def list_users(user: Dict[str, Any] = Depends(require_permission("users:read"))) -> Dict[str, Any]:
    with db_session() as conn:
        rows = rows_to_dicts(
            conn.execute(
                """
                SELECT u.id, u.business_id, u.branch_id, u.role_id, u.username, u.full_name,
                       u.email, u.status, u.last_login_at, u.created_at,
                       r.name AS role_name, r.slug AS role_slug, b.name AS branch_name
                FROM users u
                JOIN roles r ON r.id = u.role_id
                LEFT JOIN branches b ON b.id = u.branch_id
                ORDER BY u.id ASC
                """
            ).fetchall()
        )
        return {"users": rows}


@router.post("/users")
def create_user(payload: UserCreateRequest, user: Dict[str, Any] = Depends(require_permission("users:write"))) -> Dict[str, Any]:
    if payload.role_slug not in ROLE_DEFINITIONS:
        raise HTTPException(status_code=400, detail="Invalid role specified")
    with db_session() as conn:
        dup = conn.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?) OR lower(email) = lower(?)",
            (payload.username.strip(), payload.email.strip()),
        ).fetchone()
        if dup:
            raise HTTPException(status_code=400, detail="Username or email already exists")

        role_row = conn.execute("SELECT id, name FROM roles WHERE slug = ?", (payload.role_slug,)).fetchone()
        branch_id = payload.branch_id or user.get("branch_id")
        pw_hash, pw_salt = hash_password(payload.password)
        cur = conn.execute(
            """
            INSERT INTO users (business_id, branch_id, role_id, username, full_name, email, password_hash, password_salt, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                user.get("business_id"), branch_id, role_row["id"],
                payload.username.strip(), payload.full_name.strip(), payload.email.strip(),
                pw_hash, pw_salt, utc_now_iso(),
            ),
        )
        new_id = cur.lastrowid
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Created user account",
            entity_type="user",
            entity_id=str(new_id),
            details=f"{payload.full_name} ({role_row['name']})",
        )
    event_bus.publish("users_updated", {"user_id": new_id})
    return {"user": load_user_by_id(new_id)}


@router.put("/users/{target_id}")
def update_user(target_id: int, payload: UserUpdateRequest, user: Dict[str, Any] = Depends(require_permission("users:write"))) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="User not found")

        role_id = existing["role_id"]
        if payload.role_slug:
            role_row = conn.execute("SELECT id FROM roles WHERE slug = ?", (payload.role_slug,)).fetchone()
            if not role_row:
                raise HTTPException(status_code=400, detail="Invalid role slug")
            role_id = role_row["id"]

        pw_hash = existing["password_hash"]
        pw_salt = existing["password_salt"]
        if payload.password:
            pw_hash, pw_salt = hash_password(payload.password)

        conn.execute(
            """
            UPDATE users
            SET full_name = ?, email = ?, role_id = ?, branch_id = ?, status = ?, password_hash = ?, password_salt = ?
            WHERE id = ?
            """,
            (
                payload.full_name.strip() if payload.full_name else existing["full_name"],
                payload.email.strip() if payload.email else existing["email"],
                role_id,
                payload.branch_id if payload.branch_id is not None else existing["branch_id"],
                payload.status if payload.status in ("active", "disabled") else existing["status"],
                pw_hash,
                pw_salt,
                target_id,
            ),
        )
        log_activity(
            conn,
            user_id=user["id"],
            user_name=user["full_name"],
            role_name=user["role_name"],
            action="Updated user account",
            entity_type="user",
            entity_id=str(target_id),
            details=f"Updated {existing['username']}",
        )
    event_bus.publish("users_updated", {"user_id": target_id})
    return {"user": load_user_by_id(target_id)}
