import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.config import DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rows_to_dicts(rows) -> list[Dict[str, Any]]:
    return [dict(r) for r in rows]


def row_to_dict(row) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


def log_activity(
    conn: sqlite3.Connection,
    *,
    user_id: Optional[int],
    user_name: str,
    role_name: str,
    action: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    details: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO activity_logs (user_id, user_name, role_name, action, entity_type, entity_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, user_name, role_name, action, entity_type, str(entity_id) if entity_id is not None else None, details, utc_now_iso()),
    )


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    logo_svg TEXT DEFAULT '',
    industry_type TEXT NOT NULL,
    location TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    contact_phone TEXT NOT NULL,
    website TEXT DEFAULT '',
    operating_hours TEXT DEFAULT 'Mon-Sat 09:00 - 18:00',
    operating_details TEXT DEFAULT '',
    registration_number TEXT NOT NULL,
    tax_id TEXT DEFAULT '',
    currency TEXT DEFAULT 'USD',
    tax_rate REAL DEFAULT 8.5,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    location TEXT NOT NULL,
    phone TEXT DEFAULT '',
    manager_name TEXT DEFAULT '',
    is_headquarters INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    permissions_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER REFERENCES businesses(id) ON DELETE SET NULL,
    branch_id INTEGER REFERENCES branches(id) ON DELETE SET NULL,
    role_id INTEGER NOT NULL REFERENCES roles(id),
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    status TEXT DEFAULT 'active',
    last_login_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    contact_person TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    address TEXT DEFAULT '',
    products_supplied TEXT DEFAULT '',
    on_time_rate REAL DEFAULT 100.0,
    total_orders INTEGER DEFAULT 0,
    delayed_orders INTEGER DEFAULT 0,
    rating REAL DEFAULT 4.8,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER REFERENCES businesses(id) ON DELETE CASCADE,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit TEXT DEFAULT 'pcs',
    unit_price REAL NOT NULL,
    cost_price REAL NOT NULL,
    reorder_threshold INTEGER NOT NULL DEFAULT 15,
    supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
    description TEXT DEFAULT '',
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL UNIQUE REFERENCES products(id) ON DELETE CASCADE,
    branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    available_quantity INTEGER NOT NULL DEFAULT 0,
    reserved_quantity INTEGER NOT NULL DEFAULT 0,
    damaged_quantity INTEGER NOT NULL DEFAULT 0,
    last_updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    branch_id INTEGER NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    previous_qty INTEGER NOT NULL,
    delta_qty INTEGER NOT NULL,
    updated_qty INTEGER NOT NULL,
    transaction_type TEXT NOT NULL,
    reference_type TEXT DEFAULT '',
    reference_id TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    user_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_code TEXT NOT NULL UNIQUE,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity_ordered INTEGER NOT NULL,
    quantity_received INTEGER NOT NULL DEFAULT 0,
    unit_cost REAL NOT NULL,
    total_cost REAL NOT NULL,
    purchase_date TEXT NOT NULL,
    expected_date TEXT DEFAULT '',
    received_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ordered',
    notes TEXT DEFAULT '',
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_by_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    email TEXT DEFAULT '',
    phone TEXT NOT NULL,
    company TEXT DEFAULT '',
    address TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    lead_stage TEXT DEFAULT 'won',
    next_follow_up_at TEXT DEFAULT '',
    follow_up_notes TEXT DEFAULT '',
    assigned_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    total_spent REAL DEFAULT 0.0,
    orders_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customer_interactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    interaction_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    outcome TEXT DEFAULT '',
    follow_up_date TEXT DEFAULT '',
    completed INTEGER DEFAULT 0,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    user_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL UNIQUE,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
    customer_name TEXT DEFAULT 'Walk-in Customer',
    subtotal REAL NOT NULL,
    tax_amount REAL NOT NULL,
    discount_amount REAL DEFAULT 0.0,
    total_amount REAL NOT NULL,
    payment_method TEXT DEFAULT 'Card',
    status TEXT DEFAULT 'paid',
    cashier_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    cashier_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sale_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id),
    product_name TEXT NOT NULL,
    sku TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    line_total REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL UNIQUE,
    sale_id INTEGER NOT NULL UNIQUE REFERENCES sales(id) ON DELETE CASCADE,
    customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
    customer_name TEXT NOT NULL,
    subtotal REAL NOT NULL,
    tax_amount REAL NOT NULL,
    discount_amount REAL DEFAULT 0.0,
    total_amount REAL NOT NULL,
    payment_method TEXT NOT NULL,
    payment_status TEXT DEFAULT 'paid',
    issued_at TEXT NOT NULL,
    issued_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    issued_by_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS biometric_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    location TEXT NOT NULL,
    branch_id INTEGER REFERENCES branches(id) ON DELETE SET NULL,
    capabilities TEXT DEFAULT 'fingerprint+face',
    integration_mode TEXT DEFAULT 'simulated',
    api_endpoint TEXT DEFAULT '/api/biometric/device-event',
    status TEXT DEFAULT 'online',
    last_heartbeat TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    department TEXT NOT NULL,
    designation TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    assigned_role TEXT NOT NULL,
    branch_id INTEGER REFERENCES branches(id) ON DELETE SET NULL,
    employment_status TEXT DEFAULT 'active',
    authorized_device_id INTEGER REFERENCES biometric_devices(id) ON DELETE SET NULL,
    fingerprint_enrolled INTEGER DEFAULT 1,
    face_enrolled INTEGER DEFAULT 1,
    fingerprint_template_hash TEXT NOT NULL,
    face_template_hash TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    joined_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    attendance_date TEXT NOT NULL,
    check_in_time TEXT DEFAULT '',
    check_out_time TEXT DEFAULT '',
    working_hours REAL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'present',
    fingerprint_verified INTEGER DEFAULT 0,
    face_verified INTEGER DEFAULT 0,
    verification_mode TEXT DEFAULT 'simulated_biometric',
    device_id INTEGER REFERENCES biometric_devices(id) ON DELETE SET NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(employee_id, attendance_date)
);

CREATE TABLE IF NOT EXISTS attendance_exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    attendance_id INTEGER REFERENCES attendance(id) ON DELETE SET NULL,
    exception_type TEXT NOT NULL DEFAULT 'emergency_exit',
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_at TEXT NOT NULL,
    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    reviewed_by_name TEXT DEFAULT '',
    reviewed_at TEXT DEFAULT '',
    manager_notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_code TEXT NOT NULL UNIQUE,
    order_type TEXT NOT NULL DEFAULT 'supplier_inbound',
    supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
    customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
    counterparty_name TEXT NOT NULL,
    product_summary TEXT NOT NULL,
    total_quantity INTEGER NOT NULL DEFAULT 1,
    total_value REAL NOT NULL DEFAULT 0.0,
    order_date TEXT NOT NULL,
    expected_delivery_date TEXT NOT NULL,
    actual_delivery_date TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Order Placed',
    assigned_manager_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    assigned_manager_name TEXT NOT NULL,
    confirmed_by_name TEXT DEFAULT '',
    confirmed_at TEXT DEFAULT '',
    confirmation_notes TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL,
    delay_reason TEXT DEFAULT '',
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'medium',
    related_entity_type TEXT DEFAULT '',
    related_entity_id TEXT DEFAULT '',
    related_label TEXT DEFAULT '',
    responsible_role TEXT DEFAULT '',
    responsible_person TEXT DEFAULT '',
    action_required TEXT DEFAULT '',
    is_read INTEGER DEFAULT 0,
    is_resolved INTEGER DEFAULT 0,
    resolved_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    user_name TEXT NOT NULL,
    role_name TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inv_tx_product ON inventory_transactions(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sales_created ON sales(created_at);
CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(attendance_date);
CREATE INDEX IF NOT EXISTS idx_orders_expected ON orders(expected_delivery_date, status);
CREATE INDEX IF NOT EXISTS idx_notif_unresolved ON notifications(is_resolved, dedupe_key);
"""


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
