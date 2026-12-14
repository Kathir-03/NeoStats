"""Structured Policy Knowledge Base for all 5 RideWise policy PDFs (including scanned Annexures)."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PolicyClause:
    """Single searchable section/clause from a RideWise policy document."""

    doc_code: str
    doc_title: str
    version: str
    clause: str
    title: str
    content: str
    keywords: tuple[str, ...]


POLICY_CLAUSES: tuple[PolicyClause, ...] = (
    # --- RW-POL-01: Rental Agreement & Terms ---
    PolicyClause(
        doc_code="RW-POL-01",
        doc_title="Rental Agreement & Terms",
        version="v3.0 (Effective 1 Jan 2025)",
        clause="Clause 1 & 2",
        title="Eligibility and KYC Verification",
        content=(
            "1.1 Customer must be at least 18 years old and hold a valid driving licence for the vehicle class.\n"
            "1.2 One RideWise account per customer (mobile number + email).\n"
            "2.1 KYC statuses:\n"
            "- VERIFIED: Can book and pick up any vehicle.\n"
            "- PENDING: Can book in advance, but vehicle is released only after KYC is verified.\n"
            "- REJECTED: Cannot rent. Any existing booking is cancelled by RideWise.\n"
            "2.2 If KYC is still PENDING at scheduled pickup time, or is REJECTED, RideWise cancels the booking "
            "and issues a 100% full refund."
        ),
        keywords=("kyc", "verified", "pending", "rejected", "eligibility", "age", "18", "licence", "license", "account"),
    ),
    PolicyClause(
        doc_code="RW-POL-01",
        doc_title="Rental Agreement & Terms",
        version="v3.0 (Effective 1 Jan 2025)",
        clause="Clause 3",
        title="Hubs, Pickup, Return & Minimum Rental Duration",
        content=(
            "3.1 Vehicles must be picked up from and returned to the same RideWise hub. "
            "Seven Bengaluru hubs: Koramangala, Indiranagar, Jayanagar, HSR Layout, Electronic City, Whitefield, Hebbal.\n"
            "3.2 Rental period runs from scheduled pickup to scheduled return in whole hours, minimum 2 hours.\n"
            "3.3 Returning after scheduled return time is a late return under RW-POL-04."
        ),
        keywords=("hub", "hubs", "bengaluru", "bangalore", "pickup", "return", "minimum", "hours", "koramangala", "indiranagar", "jayanagar", "hsr", "electronic city", "whitefield", "hebbal"),
    ),
    PolicyClause(
        doc_code="RW-POL-01",
        doc_title="Rental Agreement & Terms",
        version="v3.0 (Effective 1 Jan 2025)",
        clause="Clause 4",
        title="Rental Charges, GST & Payment Rules",
        content=(
            "4.1 Rental charge uses the cheaper combination for booked duration: each full 24-hour block at daily_rate, "
            "and remaining hours at hourly_rate capped at 1 daily_rate.\n"
            "4.2 Example (₹80/hr, ₹700/day): 4h = ₹320; 10h = ₹700 (capped); 24h = ₹700; 27h = ₹940.\n"
            "4.3 GST at 18% is added to rental charges, penalties, and fees. Refunds include proportional GST.\n"
            "4.4 Full rental charge is paid at booking (may be completed in multiple instalments before pickup). "
            "A FAILED payment attempt is NOT a payment and is never charged."
        ),
        keywords=("rental charge", "hourly", "daily", "rate", "gst", "18%", "tax", "instalment", "installment", "failed", "payment"),
    ),
    PolicyClause(
        doc_code="RW-POL-01",
        doc_title="Rental Agreement & Terms",
        version="v3.0 (Effective 1 Jan 2025)",
        clause="Clause 5",
        title="Security Deposit & Deposit Return Visibility",
        content=(
            "5.1 Refundable security deposit collected at booking:\n"
            "- Bike / EV Bike: ₹1,000 on any rental.\n"
            "- Scooter / EV Scooter: ₹500 on rentals of 24 hours or more (no deposit if under 24 hours).\n"
            "5.2 Deposit is NOT a rental charge, carries NO GST (0%), and is returned to the original payment method "
            "within 3 working days of vehicle return. Unpaid penalties may be recovered from it.\n"
            "5.3 IMPORTANT: Deposit returns are processed directly by the payment gateway and are NOT shown in "
            "RideWise booking or payment records."
        ),
        keywords=("deposit", "security deposit", "gst", "1000", "500", "refund", "payment gateway", "working days", "missing"),
    ),
    PolicyClause(
        doc_code="RW-POL-01",
        doc_title="Rental Agreement & Terms",
        version="v3.0 (Effective 1 Jan 2025)",
        clause="Clause 6, 7, 8 & 9",
        title="Tiers, No-Shows, Customer Responsibilities & Support Contact",
        content=(
            "6.1 Customer tiers: STANDARD, SILVER, GOLD (grace periods in RW-POL-04 Annexure A).\n"
            "7.1 A booking is a no-show (NSH) if the customer neither picks up within 60 minutes of scheduled pickup "
            "nor cancels before scheduled pickup.\n"
            "7.2 No-show rental charge is NOT refunded; no extra no-show fee is charged.\n"
            "8.1-8.3 Wear a helmet, follow traffic laws, do not lend vehicle; customer pays traffic fines and assessed return damage.\n"
            "9. Support contact: support@ridewise.example | +91 80 4000 1234 (7:00 AM to 11:00 PM IST, every day)."
        ),
        keywords=("tier", "no-show", "no show", "nsh", "60 minutes", "helmet", "traffic", "fine", "contact", "phone", "email", "support"),
    ),

    # --- RW-POL-02: Cancellation & Refund Policy v1 ---
    PolicyClause(
        doc_code="RW-POL-02",
        doc_title="Cancellation & Refund Policy (Version 1)",
        version="v1 (Effective 1 Jan 2025)",
        clause="Full Policy (Pre-July 2026 Bookings)",
        title="Cancellation & Refund Rules for Bookings Made Before 1 July 2026 00:00 IST",
        content=(
            "Scope: Applies ONLY to bookings MADE BEFORE 1 July 2026, 00:00 IST (2026-06-30 18:30:00 UTC). "
            "Version is decided by when the booking was MADE (booked_at), NOT cancellation or pickup date.\n"
            "1.1 Customer cancellation refund (% of rental charge actually paid, plus proportional 18% GST):\n"
            "- 24 hours or more before scheduled pickup: 100% refund\n"
            "- 6 hours or more, but less than 24 hours before pickup: 50% refund\n"
            "- Less than 6 hours before pickup: 0% (No refund)\n"
            "2.1 Cancelled by RideWise (CNL_S, e.g., vehicle unavailable or KYC failed): 100% refund regardless of timing.\n"
            "3.1 No-show (NSH): No refund (0%).\n"
            "4.1-4.2 Refunds initiated within 3 working days, credited within 5-7 working days. Security deposits returned in full."
        ),
        keywords=("cancel", "cancellation", "refund", "v1", "version 1", "before july", "2026", "50%", "24 hours", "6 hours", "ridewise", "cnl_u", "cnl_s"),
    ),

    # --- RW-POL-03: Cancellation & Refund Policy v2 ---
    PolicyClause(
        doc_code="RW-POL-03",
        doc_title="Cancellation & Refund Policy (Version 2)",
        version="v2 (Effective 1 July 2026 00:00 IST)",
        clause="Clauses 1-4 & Annexure 1 (Scanned Schedule)",
        title="Cancellation & Refund Rules for Bookings Made On or After 1 July 2026 00:00 IST",
        content=(
            "Scope: Replaces v1 for all bookings MADE ON OR AFTER 1 July 2026, 00:00 IST (2026-06-30 18:30:00 UTC). "
            "Decided by booked_at, NOT cancelled_at.\n"
            "Annexure 1 (Approved Refund Schedule - Version 2):\n"
            "- 48 hours or more before scheduled pickup: 100% refund\n"
            "- 12 hours or more, but less than 48 hours before pickup: 75% refund\n"
            "- 2 hours or more, but less than 12 hours before pickup: 25% refund\n"
            "- Less than 2 hours before pickup: No refund (0%)\n"
            "1.2 Applied to rental charge actually paid; GST is refunded in the same proportion.\n"
            "2.1 Cancelled by RideWise (CNL_S): 100% refund in all cases.\n"
            "3.1 No-show (NSH): No refund.\n"
            "4.1 Initiated within 3 working days, credited in 5-7 working days. Security deposits returned in full on cancellation."
        ),
        keywords=("cancel", "cancellation", "refund", "v2", "version 2", "annexure 1", "july 2026", "48 hours", "12 hours", "2 hours", "75%", "25%"),
    ),

    # --- RW-POL-04: Late Return & Damage Penalty Schedule ---
    PolicyClause(
        doc_code="RW-POL-04",
        doc_title="Late Return & Damage Penalty Schedule",
        version="v2.1 (Effective 1 Jan 2025)",
        clause="Clause 1 & Annexure A (Tier Grace Period)",
        title="Late Return Fee Calculation & GOLD Grace Period",
        content=(
            "All penalties attract 18% GST.\n"
            "1.1 Lateness is measured from scheduled_end to actual_return_at.\n"
            "1.2 Each late hour or part-hour is charged at 1.5x the vehicle's hourly_rate (ceiling rounding: "
            "5 min = 1 hr, 59 min = 1 hr, 1 hr 1 min = 2 hrs).\n"
            "1.3 & Annexure A (Tier Benefits - Scanned Schedule):\n"
            "- STANDARD: No grace period.\n"
            "- SILVER: No grace period.\n"
            "- GOLD: 30 minutes grace period (up to and including 30 min late = ₹0 late fee).\n"
            "CRITICAL RULE: If a GOLD customer returns MORE than 30 minutes late, the grace period does NOT reduce "
            "lateness—the FULL lateness is charged from the first minute, just like other tiers."
        ),
        keywords=("late", "late return", "penalty", "1.5", "grace", "grace period", "gold", "silver", "standard", "30 minutes", "annexure a", "gst"),
    ),
    PolicyClause(
        doc_code="RW-POL-04",
        doc_title="Late Return & Damage Penalty Schedule",
        version="v2.1 (Effective 1 Jan 2025)",
        clause="Clause 1.5",
        title="Vehicle Model Hourly Rates & Late Fee Per Late Hour",
        content=(
            "Bikes: Royal Enfield Classic 350 (₹120/hr, ₹180 late/hr), Honda CB350 (₹130/hr, ₹195 late/hr), "
            "KTM Duke 200 (₹140/hr, ₹210 late/hr), Bajaj Pulsar NS200 (₹100/hr, ₹150 late/hr), "
            "Yamaha FZ-S (₹90/hr, ₹135 late/hr), TVS Apache RTR 160 (₹85/hr, ₹127.50 late/hr).\n"
            "Scooters: Honda Activa 6G (₹60/hr, ₹90 late/hr), Suzuki Access 125 (₹60/hr, ₹90 late/hr), "
            "TVS Jupiter (₹55/hr, ₹82.50 late/hr), Yamaha Fascino 125 (₹55/hr, ₹82.50 late/hr), "
            "Honda Dio (₹55/hr, ₹82.50 late/hr).\n"
            "EV Scooters: Ather 450X (₹80/hr, ₹120 late/hr), Ola S1 Pro (₹75/hr, ₹112.50 late/hr), "
            "TVS iQube (₹70/hr, ₹105 late/hr), Bajaj Chetak (₹70/hr, ₹105 late/hr).\n"
            "EV Bikes: Revolt RV400 (₹90/hr, ₹135 late/hr), Ultraviolette F77 (₹200/hr, ₹300 late/hr), "
            "Oben Rorr (₹100/hr, ₹150 late/hr)."
        ),
        keywords=("model", "hourly rate", "late fee", "classic 350", "cb350", "duke", "pulsar", "activa", "ather", "ola", "iqube", "chetak", "revolt", "ultraviolette", "oben"),
    ),
    PolicyClause(
        doc_code="RW-POL-04",
        doc_title="Late Return & Damage Penalty Schedule",
        version="v2.1 (Effective 1 Jan 2025)",
        clause="Clause 2 & 3",
        title="EV Low-Battery Fee & Damage Claim Status Rules",
        content=(
            "2. EV Low-Battery Charging Fee (EV scooter, EV bike):\n"
            "- Battery level at return BELOW 10%: ₹150 flat fee per rental (+18% GST = ₹177).\n"
            "- 10% or above (including exactly 10%): No fee.\n"
            "2.1 This fee is separate from and in addition to any late return fee.\n"
            "3.1 Damage claim statuses:\n"
            "- OPEN: Assessment/review in progress -> Customer NOT yet charged.\n"
            "- CHARGED: Assessed cost confirmed and charged -> Yes, customer charged.\n"
            "- DISPUTED: Customer disputed claim; under review -> NOT charged until resolved.\n"
            "- WAIVED: RideWise decided not to charge -> No.\n"
            "3.2 Lost keys are treated as damage and charged at replacement cost."
        ),
        keywords=("battery", "low battery", "10%", "150", "damage", "open", "charged", "disputed", "waived", "lost key", "lost_key", "claim"),
    ),

    # --- RW-POL-05: EV User Guide & FAQ ---
    PolicyClause(
        doc_code="RW-POL-05",
        doc_title="EV User Guide & FAQ",
        version="v1.4",
        clause="Section 1, 2 & 3",
        title="Electric Fleet Specs, Pickup Charge & Charging Steps",
        content=(
            "1. Electric fleet (Battery | Typical city range | Home full charge):\n"
            "- Ather 450X (EV scooter): 3.7 kWh | 105 km | 5h 40m\n"
            "- Ola S1 Pro (EV scooter): 4.0 kWh | 115 km | 6h 30m\n"
            "- TVS iQube (EV scooter): 3.4 kWh | 95 km | 4h 30m\n"
            "- Bajaj Chetak (EV scooter): 3.2 kWh | 100 km | 4h 50m\n"
            "- Revolt RV400 (EV bike): 3.24 kWh | 100 km | 4h 30m\n"
            "- Oben Rorr (EV bike): 4.4 kWh | 130 km | 2h (fast)\n"
            "- Ultraviolette F77 (EV bike): 7.1 kWh | 180 km | 5h\n"
            "2. Every EV leaves the hub with at least 80% charge. Eco mode gives longest range.\n"
            "3. Charging at any RideWise hub is FREE. Home charging is allowed using ONLY the supplied RideWise "
            "cable under the seat with a properly earthed 15 A socket.\n"
            "Figure 1 Charging steps: (1) Park at hub or approved charger -> (2) Switch off vehicle -> "
            "(3) Connect RideWise charging cable -> (4) Wait for green light on dashboard -> (5) Unplug and stow cable under seat."
        ),
        keywords=("ev", "electric", "range", "battery", "kwh", "charge", "charging", "home", "15 a", "socket", "eco", "80%", "cable", "green light"),
    ),
    PolicyClause(
        doc_code="RW-POL-05",
        doc_title="EV User Guide & FAQ",
        version="v1.4",
        clause="Section 4 & 5",
        title="EV Return Battery Zones, Breakdown & Battery Warning Light FAQ",
        content=(
            "Figure 2 Battery level at return:\n"
            "- RED (below 10%): ₹150 low-battery charging fee applies (+18% GST).\n"
            "- AMBER (10% - 19%): No fee, but please charge before next trip.\n"
            "- GREEN (20% and above): Ideal return level. (Exactly 10% is NOT below 10%, so NO fee.)\n"
            "5. FAQs:\n"
            "- Battery runs out mid-trip: Stop safely and call +91 80 4000 1234. Nearest hub brings a charged vehicle or tows EV. "
            "Towing is FREE if vehicle had a fault; otherwise a recovery charge may apply.\n"
            "- Low-battery return does NOT count as late return; they are separate (if both apply, both fees are charged).\n"
            "- Charging port/cable damage: Assessed by hub staff under Penalty Schedule (RW-POL-04).\n"
            "- Battery warning light: Stop riding, switch off vehicle, call RideWise Support. Do NOT open battery compartment."
        ),
        keywords=("breakdown", "runs out", "tow", "towing", "recovery", "warning light", "battery compartment", "amber", "red", "green", "10%", "port", "faq"),
    ),
)


def search_policies(query: str, doc_code: str | None = None, top_k: int = 4) -> dict:
    """Search RideWise policy clauses using keyword and phrase matching."""
    q_lower = query.strip().lower()
    tokens = set(re.findall(r"[a-z0-9_%₹-]+", q_lower))

    scored: list[tuple[int, PolicyClause]] = []
    for clause in POLICY_CLAUSES:
        if doc_code and clause.doc_code.lower() != doc_code.strip().lower():
            continue

        score = 0
        haystack = f"{clause.doc_code} {clause.title} {clause.content}".lower()

        for kw in clause.keywords:
            if kw in q_lower:
                score += 4
            elif any(tok in kw for tok in tokens if len(tok) >= 3):
                score += 2

        for tok in tokens:
            if len(tok) >= 3 and tok in haystack:
                score += 1

        if score > 0:
            scored.append((score, clause))

    scored.sort(key=lambda item: item[0], reverse=True)
    results = [item[1] for item in scored[:top_k]]

    if not results and doc_code:
        results = [c for c in POLICY_CLAUSES if c.doc_code.lower() == doc_code.strip().lower()][:top_k]

    return {
        "query": query,
        "matched_count": len(results),
        "clauses": [
            {
                "doc_code": c.doc_code,
                "doc_title": c.doc_title,
                "version": c.version,
                "clause": c.clause,
                "title": c.title,
                "content": c.content,
            }
            for c in results
        ],
    }
