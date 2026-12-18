# INDUSTRYX — Real-Time Industry Operations Management System

INDUSTRYX is a full-stack enterprise operations management web application built with **FastAPI**, **SQLite (WAL) / PostgreSQL-compatible relational schema**, **Server-Sent Events (SSE)** for real-time updates, and a responsive **Navy / White / Teal SaaS UI**.

## Quick Start

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser. On first startup, the database (`data/industryx.db`) is automatically initialized and seeded with a realistic sample enterprise (**Apex Precision Industries Ltd.**).

## Demo Credentials (All 6 Roles)

| Role | Username | Password | Scope |
| :--- | :--- | :--- | :--- |
| Administrator | `admin` | `Admin@123` | Full system, business setup, users, settings |
| Manager | `manager` | `Manager@123` | Operations monitoring, emergency exit approvals, CRM, analytics |
| Inventory Manager | `inventory` | `Inventory@123` | Inventory sync, purchases, stock adjustments, low-stock alerts |
| Billing Operator | `billing` | `Billing@123` | Sales & POS billing, invoices, customer CRM |
| Delivery Manager | `delivery` | `Delivery@123` | Supply chain, 2-day reminders, delay escalation, confirmations |
| Staff | `staff` | `Staff@123` | Overview, biometric attendance, emergency exit requests |

## Connected Operational Workflows

1. **Inventory & Billing Synchronization**:
   - Confirming a purchase receipt (`POST /api/purchases/{id}/receive`) automatically increments central inventory and logs an audit transaction.
   - Completing a sale at the billing counter (`POST /api/sales`) atomically verifies stock availability (preventing overselling), deducts quantities, issues a unique invoice (`INV-YYYY-NNNNN`), and triggers low-stock notifications if a SKU hits its reorder threshold.
2. **Biometric Attendance & Emergency Exit**:
   - **Simulated Hardware Mode** is clearly labeled in the UI when physical fingerprint/face scanners are absent.
   - Normal check-in and check-out strictly require a dual-verified HMAC biometric token (`POST /api/attendance/biometric-verify` -> `check-in` / `check-out`); unverified requests return HTTP `403`.
   - Physical biometric terminals can integrate via `POST /api/biometric/device-event`.
   - Emergency exits require a reason and explicit Manager/Administrator approval (`POST /api/attendance/exceptions/{id}/review`).
3. **2-Day Advance Delivery Reminders & Delay Prevention**:
   - `app/intelligence.py` automatically generates `T-2` (2-day advance) and `T-1` (final preparation) reminders, warns on due-today orders still in early stages, and escalates overdue orders to `Delayed` without allowing unconfirmed `Delivered` transitions.

## Running Automated Tests

```bash
python3 -m unittest discover -s tests -v
```

## PostgreSQL Production Schema

See [`db/postgres_schema.sql`](db/postgres_schema.sql) for the equivalent PostgreSQL DDL when deploying with an external PostgreSQL instance.
