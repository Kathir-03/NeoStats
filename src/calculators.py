"""Deterministic policy and billing calculators for RideWise Assist."""

from __future__ import annotations

import math
from datetime import datetime

from src.config import (
    GOLD_GRACE_MINUTES,
    GST_RATE,
    IST_TZ,
    LATE_FEE_MULTIPLIER,
    LOW_BATTERY_FEE_INR,
    LOW_BATTERY_THRESHOLD_PCT,
    POLICY_V2_CUTOFF_UTC,
    UTC_TZ,
)


def parse_utc_timestamp(ts: str) -> datetime:
    """Parse an ISO-like UTC timestamp string into a timezone-aware UTC datetime."""
    cleaned = ts.strip().replace("T", " ").rstrip("Z")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC_TZ)
    return dt.astimezone(UTC_TZ)


def format_utc_and_ist(ts: str | None) -> str | None:
    """Format a UTC timestamp string showing both UTC and IST."""
    if not ts:
        return None
    dt_utc = parse_utc_timestamp(ts)
    dt_ist = dt_utc.astimezone(IST_TZ)
    return f"{dt_utc.strftime('%Y-%m-%d %H:%M:%S')} UTC ({dt_ist.strftime('%Y-%m-%d %H:%M:%S')} IST)"


def add_gst(amount_excl_gst: float) -> dict:
    """Compute 18% GST and total rounded to 2 decimal places."""
    base = round(float(amount_excl_gst), 2)
    gst = round(base * GST_RATE, 2)
    total = round(base + gst, 2)
    return {
        "amount_excl_gst": base,
        "gst_amount": gst,
        "total_incl_gst": total,
    }


def calculate_rental_charge(hourly_rate: float, daily_rate: float, duration_hours: float) -> dict:
    """Calculate rental charge using full 24h blocks + remaining hours capped at daily_rate."""
    if duration_hours < 2:
        return {
            "error": "Minimum rental duration is 2 hours (RW-POL-01 Clause 3.2).",
            "duration_hours": duration_hours,
        }

    whole_hours = math.ceil(duration_hours)
    full_days = whole_hours // 24
    rem_hours = whole_hours % 24

    daily_part = full_days * daily_rate
    rem_raw = rem_hours * hourly_rate
    rem_capped = min(rem_raw, daily_rate) if rem_hours > 0 else 0.0
    base_charge = round(daily_part + rem_capped, 2)
    pricing = add_gst(base_charge)

    return {
        "duration_hours": whole_hours,
        "full_24h_blocks": full_days,
        "remaining_hours": rem_hours,
        "daily_part_excl_gst": round(daily_part, 2),
        "remaining_part_excl_gst": round(rem_capped, 2),
        "remaining_was_capped": rem_hours > 0 and rem_raw > daily_rate,
        **pricing,
        "citation": "RW-POL-01 Clause 4.1 & 4.3",
    }


def calculate_security_deposit(vehicle_type: str, duration_hours: float) -> dict:
    """Calculate refundable security deposit (0% GST)."""
    vtype = vehicle_type.strip().upper()
    if vtype in {"BIKE", "EV_BIKE"}:
        deposit = 1000.0
        rule = "Bike / EV Bike: ₹1,000 deposit on any rental."
    elif vtype in {"SCOOTER", "EV_SCOOTER"}:
        if duration_hours >= 24:
            deposit = 500.0
            rule = "Scooter / EV Scooter: ₹500 deposit for rentals >= 24 hours."
        else:
            deposit = 0.0
            rule = "Scooter / EV Scooter: No deposit for rentals under 24 hours."
    else:
        deposit = 0.0
        rule = f"Unknown vehicle type '{vehicle_type}'."

    return {
        "deposit_amount": deposit,
        "gst_amount": 0.0,
        "rule": rule,
        "visibility_note": (
            "Deposit returns are processed directly by the payment gateway within 3 working days "
            "and do NOT appear in RideWise payments records (RW-POL-01 Clause 5.2-5.3)."
        ),
        "citation": "RW-POL-01 Clause 5.1-5.3",
    }


def calculate_cancellation_refund(
    booked_at_utc: str,
    scheduled_start_utc: str,
    cancelled_at_utc: str | None,
    booking_status: str,
    rental_paid_excl_gst: float,
    gst_paid: float | None = None,
) -> dict:
    """Determine v1 vs v2 cancellation policy from booked_at and compute exact refund."""
    booked_dt = parse_utc_timestamp(booked_at_utc)
    start_dt = parse_utc_timestamp(scheduled_start_utc)
    status = booking_status.strip().upper()

    is_v2 = booked_dt >= POLICY_V2_CUTOFF_UTC
    policy_version = "v2 (RW-POL-03)" if is_v2 else "v1 (RW-POL-02)"

    if gst_paid is None:
        gst_paid = round(rental_paid_excl_gst * GST_RATE, 2)

    if status == "NSH":
        pct = 0.0
        reason = "No-show (NSH): No refund is given."
        citation = "RW-POL-01 Clause 7.2; RW-POL-02/03 Clause 3.1"
    elif status == "CNL_S":
        pct = 1.0
        reason = "Cancelled by RideWise (CNL_S): Always 100% refund regardless of timing."
        citation = f"{policy_version} Clause 2.1"
    else:
        if not cancelled_at_utc:
            return {"error": "cancelled_at timestamp is required to compute customer cancellation refund."}

        cancelled_dt = parse_utc_timestamp(cancelled_at_utc)
        hours_before_pickup = (start_dt - cancelled_dt).total_seconds() / 3600.0

        if hours_before_pickup <= 0:
            pct = 0.0
            reason = "Cancelled at or after scheduled pickup: 0% refund."
            citation = f"{policy_version} Clause 1.1"
        elif not is_v2:
            if hours_before_pickup >= 24:
                pct = 1.0
                reason = f"Policy v1: Cancelled {hours_before_pickup:.2f}h (>=24h) before pickup -> 100% refund."
            elif hours_before_pickup >= 6:
                pct = 0.5
                reason = f"Policy v1: Cancelled {hours_before_pickup:.2f}h (6h to <24h) before pickup -> 50% refund."
            else:
                pct = 0.0
                reason = f"Policy v1: Cancelled {hours_before_pickup:.2f}h (<6h) before pickup -> 0% refund."
            citation = "RW-POL-02 (v1) Clause 1.1-1.2"
        else:
            if hours_before_pickup >= 48:
                pct = 1.0
                reason = f"Policy v2: Cancelled {hours_before_pickup:.2f}h (>=48h) before pickup -> 100% refund."
            elif hours_before_pickup >= 12:
                pct = 0.75
                reason = f"Policy v2: Cancelled {hours_before_pickup:.2f}h (12h to <48h) before pickup -> 75% refund."
            elif hours_before_pickup >= 2:
                pct = 0.25
                reason = f"Policy v2: Cancelled {hours_before_pickup:.2f}h (2h to <12h) before pickup -> 25% refund."
            else:
                pct = 0.0
                reason = f"Policy v2: Cancelled {hours_before_pickup:.2f}h (<2h) before pickup -> 0% refund."
            citation = "RW-POL-03 (v2) Annexure 1 & Clause 1.2"

    refund_excl_gst = round(rental_paid_excl_gst * pct, 2)
    refund_gst = round(gst_paid * pct, 2)
    total_refund = round(refund_excl_gst + refund_gst, 2)

    return {
        "policy_version": policy_version,
        "booked_at": format_utc_and_ist(booked_at_utc),
        "scheduled_start": format_utc_and_ist(scheduled_start_utc),
        "cancelled_at": format_utc_and_ist(cancelled_at_utc),
        "refund_percentage": int(round(pct * 100)),
        "refund_excl_gst": refund_excl_gst,
        "refund_gst": refund_gst,
        "total_refund_incl_gst": total_refund,
        "reason": reason,
        "citation": citation,
    }


def calculate_late_return_fee(
    scheduled_end_utc: str,
    actual_return_utc: str | None,
    hourly_rate: float,
    customer_tier: str,
) -> dict:
    """Compute late return fee with ceiling hour rounding, GOLD 30-min cliff grace, and 18% GST."""
    if not actual_return_utc:
        return {
            "is_late": False,
            "late_minutes": 0.0,
            "billable_late_hours": 0,
            "grace_applied": False,
            "amount_excl_gst": 0.0,
            "gst_amount": 0.0,
            "total_incl_gst": 0.0,
            "reason": "Vehicle has not been returned yet.",
            "citation": "RW-POL-04 Clause 1",
        }

    end_dt = parse_utc_timestamp(scheduled_end_utc)
    return_dt = parse_utc_timestamp(actual_return_utc)
    late_seconds = (return_dt - end_dt).total_seconds()
    late_minutes = round(late_seconds / 60.0, 2)

    if late_seconds <= 0:
        return {
            "is_late": False,
            "late_minutes": 0.0,
            "billable_late_hours": 0,
            "grace_applied": False,
            "amount_excl_gst": 0.0,
            "gst_amount": 0.0,
            "total_incl_gst": 0.0,
            "reason": "Returned on or before scheduled return time.",
            "citation": "RW-POL-04 Clause 1.1",
        }

    tier = customer_tier.strip().upper()
    if tier == "GOLD" and late_minutes <= GOLD_GRACE_MINUTES:
        return {
            "is_late": True,
            "late_minutes": late_minutes,
            "billable_late_hours": 0,
            "grace_applied": True,
            "amount_excl_gst": 0.0,
            "gst_amount": 0.0,
            "total_incl_gst": 0.0,
            "reason": (
                f"Returned {late_minutes:.1f} min late. GOLD tier gets a {GOLD_GRACE_MINUTES}-minute "
                "grace period (up to and including 30 min) -> ₹0 late fee."
            ),
            "citation": "RW-POL-04 Clause 1.3 & Annexure A",
        }

    # Exceeded grace (or no grace): full lateness from minute 1 counts, rounded up to whole hours
    billable_hours = math.ceil(late_seconds / 3600.0)
    per_late_hour = round(hourly_rate * LATE_FEE_MULTIPLIER, 2)
    base_fee = round(billable_hours * per_late_hour, 2)
    pricing = add_gst(base_fee)

    grace_note = ""
    if tier == "GOLD":
        grace_note = (
            f" Returned {late_minutes:.1f} min late (> {GOLD_GRACE_MINUTES} min GOLD grace), "
            "so full lateness is charged from minute 1."
        )

    return {
        "is_late": True,
        "late_minutes": late_minutes,
        "billable_late_hours": billable_hours,
        "late_rate_per_hour": per_late_hour,
        "grace_applied": False,
        **pricing,
        "reason": (
            f"Returned {late_minutes:.1f} min late -> {billable_hours} billable late hour(s) "
            f"at ₹{per_late_hour:.2f}/hr (1.5x ₹{hourly_rate:.2f}).{grace_note}"
        ),
        "citation": "RW-POL-04 Clause 1.2-1.3 & Annexure A",
    }


def calculate_ev_low_battery_fee(vehicle_type: str, return_battery_pct: int | None) -> dict:
    """Calculate EV low-battery charging fee (<10% = ₹150 + 18% GST; >=10% = ₹0)."""
    vtype = vehicle_type.strip().upper()
    if vtype not in {"EV_SCOOTER", "EV_BIKE"}:
        return {
            "applicable": False,
            "amount_excl_gst": 0.0,
            "gst_amount": 0.0,
            "total_incl_gst": 0.0,
            "reason": "Not an electric vehicle.",
            "citation": "RW-POL-04 Clause 2",
        }

    if return_battery_pct is None:
        return {
            "applicable": False,
            "amount_excl_gst": 0.0,
            "gst_amount": 0.0,
            "total_incl_gst": 0.0,
            "reason": "Return battery percentage not recorded yet.",
            "citation": "RW-POL-04 Clause 2",
        }

    if return_battery_pct < LOW_BATTERY_THRESHOLD_PCT:
        pricing = add_gst(LOW_BATTERY_FEE_INR)
        return {
            "applicable": True,
            "return_battery_pct": return_battery_pct,
            **pricing,
            "reason": (
                f"Returned at {return_battery_pct}% (< {LOW_BATTERY_THRESHOLD_PCT}% RED zone) -> "
                f"₹{LOW_BATTERY_FEE_INR:.0f} flat low-battery fee + 18% GST."
            ),
            "citation": "RW-POL-04 Clause 2 & RW-POL-05 Figure 2",
        }

    return {
        "applicable": False,
        "return_battery_pct": return_battery_pct,
        "amount_excl_gst": 0.0,
        "gst_amount": 0.0,
        "total_incl_gst": 0.0,
        "reason": f"Returned at {return_battery_pct}% (>= {LOW_BATTERY_THRESHOLD_PCT}%) -> No low-battery fee.",
        "citation": "RW-POL-04 Clause 2 & RW-POL-05 Figure 2",
    }
