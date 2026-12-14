"""Unit tests for RideWise Assist calculators, policy KB, and DB guardrails."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.agent import _execute_tool, build_system_prompt, get_tools_for_role
from src.calculators import (
    calculate_cancellation_refund,
    calculate_ev_low_battery_fee,
    calculate_late_return_fee,
    calculate_rental_charge,
    calculate_security_deposit,
)
from src.db import (
    get_booking_full_audit,
    get_fleet_status,
    get_my_bookings,
    lookup_customer,
    run_readonly_sql,
    simulate_rental_quote,
)
from src.policy_kb import search_policies


class TestPolicyKB(unittest.TestCase):
    def test_v2_scanned_annexure_is_searchable(self) -> None:
        res = search_policies("version 2 cancellation 75% 48 hours")
        self.assertGreater(res["matched_count"], 0)
        combined = " ".join(c["content"] for c in res["clauses"])
        self.assertIn("75%", combined)
        self.assertIn("25%", combined)

    def test_gold_grace_annexure_is_searchable(self) -> None:
        res = search_policies("GOLD tier grace period 30 minutes")
        self.assertGreater(res["matched_count"], 0)
        combined = " ".join(c["content"] for c in res["clauses"])
        self.assertIn("30 minutes", combined)


class TestCalculators(unittest.TestCase):
    def test_rental_charge_worked_examples(self) -> None:
        # RW-POL-01 Clause 4.2: ₹80/hr, ₹700/day
        self.assertEqual(calculate_rental_charge(80, 700, 4)["amount_excl_gst"], 320.0)
        self.assertEqual(calculate_rental_charge(80, 700, 10)["amount_excl_gst"], 700.0)
        self.assertEqual(calculate_rental_charge(80, 700, 24)["amount_excl_gst"], 700.0)
        self.assertEqual(calculate_rental_charge(80, 700, 27)["amount_excl_gst"], 940.0)

    def test_security_deposit(self) -> None:
        self.assertEqual(calculate_security_deposit("BIKE", 4)["deposit_amount"], 1000.0)
        self.assertEqual(calculate_security_deposit("EV_BIKE", 2)["deposit_amount"], 1000.0)
        self.assertEqual(calculate_security_deposit("SCOOTER", 12)["deposit_amount"], 0.0)
        self.assertEqual(calculate_security_deposit("EV_SCOOTER", 24)["deposit_amount"], 500.0)

    def test_cancellation_v1_vs_v2_utc_ist_boundary(self) -> None:
        # 2026-06-30 18:29:59 UTC == 2026-06-30 23:59:59 IST -> v1 applies
        v1 = calculate_cancellation_refund(
            booked_at_utc="2026-06-30 18:29:59",
            scheduled_start_utc="2026-07-05 10:00:00",
            cancelled_at_utc="2026-07-05 00:00:00",  # 10 hours before pickup
            booking_status="CNL_U",
            rental_paid_excl_gst=500.0,
            gst_paid=90.0,
        )
        self.assertIn("v1", v1["policy_version"])
        self.assertEqual(v1["refund_percentage"], 50)
        self.assertEqual(v1["refund_excl_gst"], 250.0)
        self.assertEqual(v1["refund_gst"], 45.0)

        # 2026-06-30 18:30:00 UTC == 2026-07-01 00:00:00 IST -> v2 applies
        v2 = calculate_cancellation_refund(
            booked_at_utc="2026-06-30 18:30:00",
            scheduled_start_utc="2026-07-05 10:00:00",
            cancelled_at_utc="2026-07-05 00:00:00",  # 10 hours before pickup -> 25% under v2
            booking_status="CNL_U",
            rental_paid_excl_gst=500.0,
            gst_paid=90.0,
        )
        self.assertIn("v2", v2["policy_version"])
        self.assertEqual(v2["refund_percentage"], 25)
        self.assertEqual(v2["refund_excl_gst"], 125.0)

    def test_late_return_gold_cliff_rule(self) -> None:
        # Exactly 30 min late for GOLD -> ₹0
        r30 = calculate_late_return_fee(
            scheduled_end_utc="2026-08-15 08:30:00",
            actual_return_utc="2026-08-15 09:00:00",
            hourly_rate=100.0,
            customer_tier="GOLD",
        )
        self.assertTrue(r30["grace_applied"])
        self.assertEqual(r30["total_incl_gst"], 0.0)

        # 31 min late for GOLD -> full lateness charged from minute 1 -> 1 hour = ₹150 + 18% GST = ₹177
        r31 = calculate_late_return_fee(
            scheduled_end_utc="2026-08-15 08:30:00",
            actual_return_utc="2026-08-15 09:01:00",
            hourly_rate=100.0,
            customer_tier="GOLD",
        )
        self.assertFalse(r31["grace_applied"])
        self.assertEqual(r31["billable_late_hours"], 1)
        self.assertEqual(r31["amount_excl_gst"], 150.0)
        self.assertEqual(r31["total_incl_gst"], 177.0)

        # 61 min late for STANDARD -> 2 hours -> ₹300 excl GST
        r61 = calculate_late_return_fee(
            scheduled_end_utc="2026-08-15 08:30:00",
            actual_return_utc="2026-08-15 09:31:00",
            hourly_rate=100.0,
            customer_tier="STANDARD",
        )
        self.assertEqual(r61["billable_late_hours"], 2)
        self.assertEqual(r61["amount_excl_gst"], 300.0)

    def test_ev_low_battery_boundary(self) -> None:
        fee_9 = calculate_ev_low_battery_fee("EV_SCOOTER", 9)
        self.assertTrue(fee_9["applicable"])
        self.assertEqual(fee_9["amount_excl_gst"], 150.0)
        self.assertEqual(fee_9["total_incl_gst"], 177.0)

        fee_10 = calculate_ev_low_battery_fee("EV_SCOOTER", 10)
        self.assertFalse(fee_10["applicable"])
        self.assertEqual(fee_10["total_incl_gst"], 0.0)


class TestDatabaseAndSecurity(unittest.TestCase):
    def test_customer_cannot_access_other_customer_booking(self) -> None:
        # B-0001 belongs to CUST0001; CUST0002 must be denied
        denied = get_booking_full_audit("Customer", "CUST0002", "B-0001")
        self.assertIn("error", denied)
        self.assertIn("ACCESS_DENIED", denied["error"])

        # CUST0001 can access B-0001 and gets GOLD 20-min grace = ₹0 late fee
        ok = get_booking_full_audit("Customer", "CUST0001", "B-0001")
        self.assertNotIn("error", ok)
        self.assertTrue(ok["policy_calculations"]["late_return_fee"]["grace_applied"])
        self.assertEqual(ok["policy_calculations"]["late_return_fee"]["total_incl_gst"], 0.0)

    def test_failed_payment_excluded_from_success_totals(self) -> None:
        # B-0002 has PAY00002 FAILED (270) and PAY00003 SUCCESS (270)
        audit = get_booking_full_audit("Support Agent", None, "B-0002")
        self.assertEqual(audit["payments_summary"]["successful_totals_by_type"]["BOOKING"]["amount_excl_gst"], 270.0)
        self.assertEqual(len(audit["payments_summary"]["failed_attempts_not_charged"]), 1)

    def test_customer_blocked_from_agent_sql_and_lookup(self) -> None:
        sql_res = run_readonly_sql("Customer", "SELECT * FROM customers")
        self.assertIn("ACCESS_DENIED", sql_res["error"])
        lookup_res = lookup_customer("Customer", "CUST0001")
        self.assertIn("ACCESS_DENIED", lookup_res["error"])

    def test_support_agent_sql_guardrails(self) -> None:
        self.assertIn("SQL_REJECTED", run_readonly_sql("Support Agent", "DELETE FROM customers")["error"])
        self.assertIn("SQL_REJECTED", run_readonly_sql("Support Agent", "SELECT 1; DROP TABLE bookings")["error"])
        self.assertIn("SQL_REJECTED", run_readonly_sql("Support Agent", "PRAGMA table_info(customers)")["error"])

        ok_sql = run_readonly_sql("Support Agent", "SELECT COUNT(*) AS cnt FROM customers")
        self.assertEqual(ok_sql["rows"][0]["cnt"], 200)

    def test_my_bookings_and_quote(self) -> None:
        bookings = get_my_bookings("CUST0106")
        self.assertEqual(bookings["count"], 57)
        fleet = get_fleet_status("Support Agent")
        self.assertEqual(fleet["count"], 60)
        customers = run_readonly_sql("Support Agent", "SELECT customer_id FROM customers")
        self.assertEqual(customers["row_count"], 200)
        self.assertFalse(customers["truncated"])
        quote = simulate_rental_quote("Ather 450X", 10)
        self.assertEqual(quote["quotes"][0]["rental_charge"]["amount_excl_gst"], 700.0)


class TestAgentGuardrails(unittest.TestCase):
    def test_customer_tool_surface_excludes_agent_tools(self) -> None:
        names = {t["function"]["name"] for t in get_tools_for_role("Customer")}
        self.assertNotIn("run_readonly_sql", names)
        self.assertNotIn("lookup_customer", names)
        self.assertNotIn("get_fleet_status", names)

    def test_execute_tool_blocks_agent_tool_for_customer(self) -> None:
        res = _execute_tool("run_readonly_sql", {"sql": "SELECT 1"}, "Customer", "CUST0001")
        self.assertIn("ACCESS_DENIED", res["error"])

    def test_system_prompt_enforces_domain_scope(self) -> None:
        prompt = build_system_prompt("Customer", "CUST0001")
        self.assertIn("STRICT DOMAIN SCOPE", prompt)
        self.assertIn("off-topic", prompt)


if __name__ == "__main__":
    unittest.main()
