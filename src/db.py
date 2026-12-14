"""Read-only SQLite access layer with Python-enforced role entitlements and SQL guardrails."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import Any

from src.calculators import (
    calculate_cancellation_refund,
    calculate_ev_low_battery_fee,
    calculate_late_return_fee,
    calculate_rental_charge,
    calculate_security_deposit,
    format_utc_and_ist,
    parse_utc_timestamp,
)
from src.config import SQL_MAX_ROWS, UTC_TZ, resolve_db_path

FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK)\b",
    re.IGNORECASE,
)


def _connect_readonly() -> sqlite3.Connection:
    """Open ridewise.db strictly in SQLite read-only URI mode."""
    db_path = resolve_db_path()
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _require_support_agent(role: str) -> dict[str, str] | None:
    if role != "Support Agent":
        return {"error": "ACCESS_DENIED: This operational tool is restricted to Support Agents."}
    return None


def validate_customer_id(customer_id: str) -> dict[str, Any] | None:
    """Verify whether a customer_id exists (used for session initialization)."""
    cid = customer_id.strip().upper()
    with _connect_readonly() as conn:
        row = conn.execute(
            "SELECT customer_id, full_name, kyc_status, customer_tier FROM customers WHERE customer_id = ?",
            (cid,),
        ).fetchone()
    return dict(row) if row else None


def get_my_profile(session_customer_id: str) -> dict[str, Any]:
    """Fetch profile details strictly for the logged-in customer."""
    cid = session_customer_id.strip().upper()
    with _connect_readonly() as conn:
        row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (cid,)).fetchone()
    if not row:
        return {"error": f"Customer {cid} not found."}
    data = dict(row)
    data["created_at_formatted"] = format_utc_and_ist(data.get("created_at"))
    return data


def get_my_bookings(
    session_customer_id: str,
    booking_status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List bookings belonging strictly to the logged-in customer."""
    cid = session_customer_id.strip().upper()
    safe_limit = max(1, min(limit, SQL_MAX_ROWS))

    sql = (
        "SELECT b.booking_id, b.booking_status, b.booked_at, b.scheduled_start, b.scheduled_end, "
        "b.actual_return_at, b.cancelled_at, b.return_battery_pct, "
        "v.vehicle_id, v.model, v.vehicle_type, v.hub_name, v.hourly_rate, v.daily_rate "
        "FROM bookings b "
        "JOIN vehicles v ON b.vehicle_id = v.vehicle_id "
        "WHERE b.customer_id = ?"
    )
    params: list[Any] = [cid]
    if booking_status:
        sql += " AND b.booking_status = ?"
        params.append(booking_status.strip().upper())

    sql += " ORDER BY b.booked_at DESC LIMIT ?"
    params.append(safe_limit)

    with _connect_readonly() as conn:
        rows = _rows_to_dicts(conn.execute(sql, params).fetchall())

    for r in rows:
        for col in ("booked_at", "scheduled_start", "scheduled_end", "actual_return_at", "cancelled_at"):
            r[f"{col}_fmt"] = format_utc_and_ist(r.get(col))

    return {"customer_id": cid, "count": len(rows), "bookings": rows}


def get_booking_full_audit(
    role: str,
    session_customer_id: str | None,
    booking_id: str,
) -> dict[str, Any]:
    """Fetch complete booking, vehicle, payment, damage, and deterministic policy calculation audit."""
    bid = booking_id.strip().upper()

    with _connect_readonly() as conn:
        row = conn.execute(
            """
            SELECT
                b.*,
                c.full_name, c.kyc_status, c.customer_tier, c.city,
                v.registration_no, v.vehicle_type, v.model, v.hub_name,
                v.hourly_rate, v.daily_rate, v.battery_capacity_kwh, v.status AS vehicle_status
            FROM bookings b
            JOIN customers c ON b.customer_id = c.customer_id
            JOIN vehicles v ON b.vehicle_id = v.vehicle_id
            WHERE b.booking_id = ?
            """,
            (bid,),
        ).fetchone()

        if not row:
            return {"error": f"Booking {bid} not found."}

        booking = dict(row)

        # Code-enforced ownership boundary for Customer sessions
        if role != "Support Agent":
            expected_cid = (session_customer_id or "").strip().upper()
            if booking["customer_id"] != expected_cid:
                return {
                    "error": f"ACCESS_DENIED: Booking {bid} does not belong to your account ({expected_cid})."
                }

        payments = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM payments WHERE booking_id = ? ORDER BY paid_at ASC",
                (bid,),
            ).fetchall()
        )
        damages = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM damage_reports WHERE booking_id = ? ORDER BY reported_at ASC",
                (bid,),
            ).fetchall()
        )

    # Summarize payments cleanly (never counting FAILED attempts as paid!)
    success_by_type: dict[str, dict[str, float]] = {}
    failed_attempts: list[dict[str, Any]] = []
    pending_payments: list[dict[str, Any]] = []

    for p in payments:
        p["paid_at_fmt"] = format_utc_and_ist(p.get("paid_at"))
        pstatus = p["payment_status"]
        ptype = p["payment_type"]
        if pstatus == "SUCCESS":
            bucket = success_by_type.setdefault(ptype, {"amount_excl_gst": 0.0, "gst_amount": 0.0})
            bucket["amount_excl_gst"] = round(bucket["amount_excl_gst"] + float(p["amount"]), 2)
            bucket["gst_amount"] = round(bucket["gst_amount"] + float(p["gst_amount"]), 2)
        elif pstatus == "FAILED":
            failed_attempts.append(p)
        else:
            pending_payments.append(p)

    # Duration & deterministic policy calculations
    start_dt = parse_utc_timestamp(booking["scheduled_start"])
    end_dt = parse_utc_timestamp(booking["scheduled_end"])
    booked_hours = (end_dt - start_dt).total_seconds() / 3600.0

    rental_calc = calculate_rental_charge(booking["hourly_rate"], booking["daily_rate"], booked_hours)
    deposit_calc = calculate_security_deposit(booking["vehicle_type"], booked_hours)

    late_calc = calculate_late_return_fee(
        scheduled_end_utc=booking["scheduled_end"],
        actual_return_utc=booking.get("actual_return_at"),
        hourly_rate=booking["hourly_rate"],
        customer_tier=booking["customer_tier"],
    )
    ev_battery_calc = calculate_ev_low_battery_fee(
        vehicle_type=booking["vehicle_type"],
        return_battery_pct=booking.get("return_battery_pct"),
    )

    cancellation_calc = None
    if booking["booking_status"] in {"CNL_U", "CNL_S", "NSH"}:
        paid_booking = success_by_type.get("BOOKING", {"amount_excl_gst": 0.0, "gst_amount": 0.0})
        cancellation_calc = calculate_cancellation_refund(
            booked_at_utc=booking["booked_at"],
            scheduled_start_utc=booking["scheduled_start"],
            cancelled_at_utc=booking.get("cancelled_at"),
            booking_status=booking["booking_status"],
            rental_paid_excl_gst=paid_booking["amount_excl_gst"],
            gst_paid=paid_booking["gst_amount"],
        )

    for col in ("booked_at", "scheduled_start", "scheduled_end", "actual_return_at", "cancelled_at"):
        booking[f"{col}_fmt"] = format_utc_and_ist(booking.get(col))

    return {
        "booking": booking,
        "booked_duration_hours": round(booked_hours, 2),
        "payments_summary": {
            "successful_totals_by_type": success_by_type,
            "failed_attempts_not_charged": failed_attempts,
            "pending_payments": pending_payments,
            "all_transactions": payments,
            "deposit_refund_note": (
                "Security deposit refunds are processed directly by the payment gateway "
                "and are NOT recorded in RideWise payments table (RW-POL-01 Clause 5.3)."
            ),
        },
        "damage_reports": damages,
        "policy_calculations": {
            "expected_rental_charge": rental_calc,
            "expected_security_deposit": deposit_calc,
            "late_return_fee": late_calc,
            "ev_low_battery_fee": ev_battery_calc,
            "cancellation_refund": cancellation_calc,
        },
    }


def simulate_cancellation_refund_for_booking(
    role: str,
    session_customer_id: str | None,
    booking_id: str,
    hypothetical_cancel_utc: str | None = None,
) -> dict[str, Any]:
    """Simulate a customer cancellation refund for a booking at a given (or current) UTC time."""
    audit = get_booking_full_audit(role, session_customer_id, booking_id)
    if "error" in audit:
        return audit

    booking = audit["booking"]
    cancel_ts = hypothetical_cancel_utc or datetime.now(UTC_TZ).strftime("%Y-%m-%d %H:%M:%S")
    paid_booking = audit["payments_summary"]["successful_totals_by_type"].get(
        "BOOKING", {"amount_excl_gst": 0.0, "gst_amount": 0.0}
    )

    sim = calculate_cancellation_refund(
        booked_at_utc=booking["booked_at"],
        scheduled_start_utc=booking["scheduled_start"],
        cancelled_at_utc=cancel_ts,
        booking_status="CNL_U",
        rental_paid_excl_gst=paid_booking["amount_excl_gst"],
        gst_paid=paid_booking["gst_amount"],
    )
    return {
        "booking_id": booking["booking_id"],
        "current_status": booking["booking_status"],
        "rental_paid_excl_gst": paid_booking["amount_excl_gst"],
        "gst_paid": paid_booking["gst_amount"],
        "simulation": sim,
    }


def simulate_rental_quote(vehicle_model_or_type: str, duration_hours: float) -> dict[str, Any]:
    """Compute a price + deposit quote using actual vehicle catalog rates in ridewise.db."""
    query = f"%{vehicle_model_or_type.strip()}%"
    with _connect_readonly() as conn:
        rows = _rows_to_dicts(
            conn.execute(
                """
                SELECT DISTINCT model, vehicle_type, hourly_rate, daily_rate, battery_capacity_kwh
                FROM vehicles
                WHERE LOWER(model) LIKE LOWER(?) OR LOWER(vehicle_type) LIKE LOWER(?)
                LIMIT 5
                """,
                (query, query),
            ).fetchall()
        )

    if not rows:
        return {"error": f"No vehicle found matching '{vehicle_model_or_type}'."}

    quotes = []
    for v in rows:
        quotes.append({
            "model": v["model"],
            "vehicle_type": v["vehicle_type"],
            "hourly_rate": v["hourly_rate"],
            "daily_rate": v["daily_rate"],
            "rental_charge": calculate_rental_charge(v["hourly_rate"], v["daily_rate"], duration_hours),
            "security_deposit": calculate_security_deposit(v["vehicle_type"], duration_hours),
        })
    return {"duration_hours": duration_hours, "quotes": quotes}


# --- Support Agent-Only Operational Tools ---


def lookup_customer(role: str, query: str) -> dict[str, Any]:
    """Search customers by ID, name, email, or phone (Support Agent only)."""
    denied = _require_support_agent(role)
    if denied:
        return denied

    like_q = f"%{query.strip()}%"
    with _connect_readonly() as conn:
        rows = _rows_to_dicts(
            conn.execute(
                """
                SELECT customer_id, full_name, phone, email, city, kyc_status, customer_tier, created_at
                FROM customers
                WHERE UPPER(customer_id) = UPPER(?)
                   OR LOWER(full_name) LIKE LOWER(?)
                   OR LOWER(email) LIKE LOWER(?)
                   OR phone LIKE ?
                LIMIT 20
                """,
                (query.strip(), like_q, like_q, like_q),
            ).fetchall()
        )
    return {"query": query, "count": len(rows), "customers": rows}


def get_fleet_status(
    role: str,
    hub_name: str | None = None,
    vehicle_type: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Inspect fleet availability and status across hubs (Support Agent only)."""
    denied = _require_support_agent(role)
    if denied:
        return denied

    sql = (
        "SELECT vehicle_id, registration_no, vehicle_type, model, hub_name, "
        "hourly_rate, daily_rate, battery_capacity_kwh, status "
        "FROM vehicles WHERE 1=1"
    )
    params: list[Any] = []
    if hub_name:
        sql += " AND LOWER(hub_name) LIKE LOWER(?)"
        params.append(f"%{hub_name.strip()}%")
    if vehicle_type:
        sql += " AND UPPER(vehicle_type) = UPPER(?)"
        params.append(vehicle_type.strip())
    if status:
        sql += " AND UPPER(status) = UPPER(?)"
        params.append(status.strip())

    sql += f" ORDER BY hub_name, vehicle_type, model LIMIT {SQL_MAX_ROWS}"
    with _connect_readonly() as conn:
        rows = _rows_to_dicts(conn.execute(sql, params).fetchall())
    return {"count": len(rows), "vehicles": rows}


def _strip_sql_comments(sql: str) -> str:
    no_block = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    no_line = re.sub(r"--[^\r\n]*", " ", no_block)
    return no_line.strip()


def run_readonly_sql(role: str, sql: str) -> dict[str, Any]:
    """Execute a validated read-only SELECT/WITH query on ridewise.db (Support Agent only)."""
    denied = _require_support_agent(role)
    if denied:
        return denied

    cleaned = _strip_sql_comments(sql)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not cleaned:
        return {"error": "SQL query is empty."}
    if ";" in cleaned:
        return {"error": "SQL_REJECTED: Multiple SQL statements are not allowed."}
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return {"error": "SQL_REJECTED: Only SELECT or WITH read-only queries are allowed."}
    if FORBIDDEN_SQL_KEYWORDS.search(cleaned):
        return {"error": "SQL_REJECTED: Write or administrative SQL keywords are prohibited."}

    try:
        with _connect_readonly() as conn:
            cursor = conn.execute(cleaned)
            fetched = cursor.fetchmany(SQL_MAX_ROWS + 1)
            columns = [desc[0] for desc in (cursor.description or [])]
    except sqlite3.Error as exc:
        return {"error": f"SQL_ERROR: {exc}"}

    truncated = len(fetched) > SQL_MAX_ROWS
    rows = _rows_to_dicts(fetched[:SQL_MAX_ROWS])
    return {
        "columns": columns,
        "row_count": len(rows),
        "truncated": truncated,
        "rows": rows,
    }
