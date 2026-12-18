import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request, status

from app.config import SECRET_KEY, TOKEN_TTL_SECONDS
from app.database import db_session

ROLE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "admin": {
        "name": "Administrator",
        "description": "Full access to business registration, operations, users, security, and settings.",
        "modules": [
            "overview", "business", "inventory", "purchases", "sales",
            "customers", "employees", "attendance", "supply_chain", "deliveries",
            "notifications", "analytics", "insights", "reports", "users", "settings",
        ],
        "permissions": [
            "overview:read", "business:read", "business:write",
            "inventory:read", "inventory:write", "purchases:read", "purchases:write",
            "sales:read", "sales:write", "customers:read", "customers:write",
            "employees:read", "employees:write", "attendance:read", "attendance:write",
            "attendance:approve", "biometric:admin",
            "supply_chain:read", "supply_chain:write", "deliveries:read", "deliveries:write",
            "deliveries:confirm", "notifications:read", "notifications:write",
            "analytics:read", "insights:read", "reports:read", "reports:export",
            "users:read", "users:write", "settings:read", "settings:write",
        ],
    },
    "manager": {
        "name": "Manager",
        "description": "Monitors operations, approves attendance exceptions, oversees CRM, inventory, and deliveries.",
        "modules": [
            "overview", "business", "inventory", "purchases", "sales",
            "customers", "employees", "attendance", "supply_chain", "deliveries",
            "notifications", "analytics", "insights", "reports",
        ],
        "permissions": [
            "overview:read", "business:read",
            "inventory:read", "inventory:write", "purchases:read", "purchases:write",
            "sales:read", "customers:read", "customers:write",
            "employees:read", "employees:write", "attendance:read", "attendance:write",
            "attendance:approve",
            "supply_chain:read", "supply_chain:write", "deliveries:read", "deliveries:write",
            "deliveries:confirm", "notifications:read", "notifications:write",
            "analytics:read", "insights:read", "reports:read", "reports:export",
        ],
    },
    "staff": {
        "name": "Staff",
        "description": "Accesses personal attendance, emergency exit requests, overview, and assigned notifications.",
        "modules": ["overview", "attendance", "customers", "notifications"],
        "permissions": [
            "overview:read", "attendance:read", "attendance:write",
            "customers:read", "notifications:read",
        ],
    },
    "inventory_manager": {
        "name": "Inventory Manager",
        "description": "Manages product catalog, stock synchronization, purchase receipts, suppliers, and stock alerts.",
        "modules": [
            "overview", "inventory", "purchases", "supply_chain",
            "notifications", "analytics", "insights", "reports",
        ],
        "permissions": [
            "overview:read", "inventory:read", "inventory:write",
            "purchases:read", "purchases:write", "supply_chain:read", "supply_chain:write",
            "notifications:read", "notifications:write",
            "analytics:read", "insights:read", "reports:read", "reports:export",
        ],
    },
    "billing_operator": {
        "name": "Billing Operator",
        "description": "Operates sales counter, generates customer invoices, and manages customer records.",
        "modules": ["overview", "sales", "customers", "inventory", "notifications", "reports"],
        "permissions": [
            "overview:read", "sales:read", "sales:write",
            "customers:read", "customers:write", "inventory:read",
            "notifications:read", "reports:read", "reports:export",
        ],
    },
    "delivery_manager": {
        "name": "Delivery Manager",
        "description": "Manages suppliers, shipment tracking, 2-day reminders, delay prevention, and confirmations.",
        "modules": [
            "overview", "supply_chain", "deliveries", "notifications",
            "analytics", "insights", "reports",
        ],
        "permissions": [
            "overview:read", "supply_chain:read", "supply_chain:write",
            "deliveries:read", "deliveries:write", "deliveries:confirm",
            "notifications:read", "notifications:write",
            "analytics:read", "insights:read", "reports:read", "reports:export",
        ],
    },
}


def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return base64.b64encode(dk).decode("ascii"), salt


def verify_password(password: str, password_hash: str, salt: str) -> bool:
    computed, _ = hash_password(password, salt)
    return hmac.compare_digest(computed, password_hash)


def hash_biometric_template(employee_code: str, modality: str, device_secret: str = "IX-BIO-VAULT") -> str:
    payload = f"{device_secret}:{employee_code}:{modality}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def create_access_token(user_id: int, username: str, role_slug: str) -> str:
    payload = {
        "uid": user_id,
        "sub": username,
        "role": role_slug,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get("industryx_token")
    if cookie_token:
        return cookie_token
    q_token = request.query_params.get("token")
    if q_token:
        return q_token
    return None


def load_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.business_id, u.branch_id, u.role_id, u.username, u.full_name,
                   u.email, u.status, u.last_login_at, u.created_at,
                   r.name AS role_name, r.slug AS role_slug, r.permissions_json,
                   b.name AS branch_name
            FROM users u
            JOIN roles r ON r.id = u.role_id
            LEFT JOIN branches b ON b.id = u.branch_id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
        if not row:
            return None
        user = dict(row)
        perms_data = json.loads(user.pop("permissions_json") or "{}")
        user["permissions"] = perms_data.get("permissions", [])
        user["modules"] = perms_data.get("modules", [])
        return user


async def get_current_user(request: Request) -> Dict[str, Any]:
    token = extract_token(request)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session token")
    user = load_user_by_id(int(payload["uid"]))
    if not user or user["status"] != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive or not found")
    return user


def require_permission(permission: str):
    async def _checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if permission not in user.get("permissions", []):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: requires '{permission}' ({user['role_name']} role)",
            )
        return user

    return _checker


def require_any_permission(permissions: List[str]):
    async def _checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        user_perms = set(user.get("permissions", []))
        if not any(p in user_perms for p in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: requires one of {permissions}",
            )
        return user

    return _checker
