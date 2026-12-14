"""NeoStats OpenAI tool-calling agent with role-scoped tools and rate-limit resilience."""

from __future__ import annotations

import json
import time
from typing import Any

from openai import APIConnectionError, APIError, APITimeoutError, OpenAI, RateLimitError

from src.config import get_settings
from src.db import (
    get_booking_full_audit,
    get_fleet_status,
    get_my_bookings,
    get_my_profile,
    lookup_customer,
    run_readonly_sql,
    simulate_cancellation_refund_for_booking,
    simulate_rental_quote,
)
from src.policy_kb import search_policies

MAX_TOOL_ITERATIONS = 6
MAX_HISTORY_MESSAGES = 12
RETRY_DELAYS_SEC = (1.5, 3.0, 6.0)

SCHEMA_SUMMARY = """
Database: ridewise.db (SQLite, all timestamps stored in UTC; policy cutoffs are in IST = UTC+05:30).
Tables:
- customers(customer_id PK, full_name, phone, email, city, date_of_birth, driving_license_no, kyc_status [VERIFIED|PENDING|REJECTED], customer_tier [STANDARD|SILVER|GOLD], created_at)
  Note: city has both 'Bengaluru' and 'Bangalore'.
- vehicles(vehicle_id PK, registration_no, vehicle_type [BIKE|SCOOTER|EV_SCOOTER|EV_BIKE], model, hub_name, hourly_rate, daily_rate, battery_capacity_kwh, status [ACTIVE|MAINTENANCE|RETIRED], commissioned_on)
- bookings(booking_id PK, customer_id FK, vehicle_id FK, booked_at, scheduled_start, scheduled_end, actual_return_at, cancelled_at, booking_status [UPC|ONG|CMP|CNL_U|CNL_S|NSH], return_battery_pct)
- payments(payment_id PK, booking_id FK, payment_type [BOOKING|DEPOSIT|PENALTY|REFUND], amount [excl GST; refunds negative], gst_amount, payment_method, payment_status [SUCCESS|FAILED|PENDING], transaction_ref, paid_at, remarks)
  Note: FAILED payments are declined retries and are NEVER charged. Deposit returns are NOT in payments (gateway handles directly).
- damage_reports(report_id PK, booking_id FK, vehicle_id FK, reported_by [CUSTOMER|HUB_STAFF], damage_category, severity, description, assessed_cost, claim_status [OPEN|CHARGED|WAIVED|DISPUTED], reported_at)
""".strip()


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "search_policies": {
        "type": "function",
        "function": {
            "name": "search_policies",
            "description": (
                "Search RideWise's 5 policy documents (Rental Terms RW-POL-01, Cancellation v1 RW-POL-02, "
                "Cancellation v2 RW-POL-03, Late/Damage Penalties RW-POL-04 incl. GOLD grace, EV Guide RW-POL-05)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords or topic to look up"},
                    "doc_code": {
                        "type": "string",
                        "description": "Optional filter: RW-POL-01, RW-POL-02, RW-POL-03, RW-POL-04, or RW-POL-05",
                    },
                },
                "required": ["query"],
            },
        },
    },
    "get_my_profile": {
        "type": "function",
        "function": {
            "name": "get_my_profile",
            "description": "Get the logged-in customer's own profile (name, KYC status, tier, city, licence).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    "get_my_bookings": {
        "type": "function",
        "function": {
            "name": "get_my_bookings",
            "description": "List the logged-in customer's own bookings, optionally filtered by status (UPC, ONG, CMP, CNL_U, CNL_S, NSH).",
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_status": {"type": "string", "description": "Optional status filter"},
                    "limit": {"type": "integer", "description": "Max rows to return (default 100)"},
                },
                "required": [],
            },
        },
    },
    "get_booking_full_audit": {
        "type": "function",
        "function": {
            "name": "get_booking_full_audit",
            "description": (
                "Fetch complete booking details, vehicle, payments (separating SUCCESS vs FAILED vs REFUND), "
                "damage reports, AND deterministic policy fee/refund calculations for one booking_id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_id": {"type": "string", "description": "Booking ID such as B-0001"},
                },
                "required": ["booking_id"],
            },
        },
    },
    "simulate_cancellation_refund": {
        "type": "function",
        "function": {
            "name": "simulate_cancellation_refund",
            "description": (
                "Simulate the exact v1/v2 cancellation refund for a booking at a hypothetical (or current) UTC timestamp."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_id": {"type": "string", "description": "Booking ID such as B-0001"},
                    "hypothetical_cancel_utc": {
                        "type": "string",
                        "description": "Optional UTC timestamp 'YYYY-MM-DD HH:MM:SS' (defaults to now UTC)",
                    },
                },
                "required": ["booking_id"],
            },
        },
    },
    "simulate_rental_quote": {
        "type": "function",
        "function": {
            "name": "simulate_rental_quote",
            "description": "Calculate an official rental price (excl. & incl. 18% GST) and security deposit quote for a vehicle model or type.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_model_or_type": {
                        "type": "string",
                        "description": "Model name (e.g. 'Ather 450X') or type ('BIKE', 'SCOOTER', 'EV_SCOOTER', 'EV_BIKE')",
                    },
                    "duration_hours": {"type": "number", "description": "Rental duration in hours (minimum 2)"},
                },
                "required": ["vehicle_model_or_type", "duration_hours"],
            },
        },
    },
    "lookup_customer": {
        "type": "function",
        "function": {
            "name": "lookup_customer",
            "description": "Support Agent only: Find customers by customer_id, full name, email, or mobile number.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Customer ID, name, email, or phone"},
                },
                "required": ["query"],
            },
        },
    },
    "get_fleet_status": {
        "type": "function",
        "function": {
            "name": "get_fleet_status",
            "description": "Support Agent only: Inspect vehicle inventory across hubs, types, or statuses (ACTIVE, MAINTENANCE, RETIRED).",
            "parameters": {
                "type": "object",
                "properties": {
                    "hub_name": {"type": "string"},
                    "vehicle_type": {"type": "string"},
                    "status": {"type": "string"},
                },
                "required": [],
            },
        },
    },
    "run_readonly_sql": {
        "type": "function",
        "function": {
            "name": "run_readonly_sql",
            "description": (
                "Support Agent only: Run a read-only SQLite SELECT or WITH query against ridewise.db for aggregations, "
                "cross-customer reports, or operational lookups. Max 200 rows returned."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "Read-only SELECT or WITH SQLite query"},
                },
                "required": ["sql"],
            },
        },
    },
}

CUSTOMER_TOOL_NAMES = (
    "get_my_profile",
    "get_my_bookings",
    "get_booking_full_audit",
    "simulate_cancellation_refund",
    "simulate_rental_quote",
    "search_policies",
)

AGENT_TOOL_NAMES = (
    "get_booking_full_audit",
    "simulate_cancellation_refund",
    "simulate_rental_quote",
    "search_policies",
    "lookup_customer",
    "get_fleet_status",
    "run_readonly_sql",
)


def get_tools_for_role(role: str) -> list[dict[str, Any]]:
    """Return only the OpenAI tool schemas permitted for the active role."""
    names = AGENT_TOOL_NAMES if role == "Support Agent" else CUSTOMER_TOOL_NAMES
    return [TOOL_SCHEMAS[n] for n in names]


def build_system_prompt(role: str, session_customer_id: str | None) -> str:
    """Construct the role-aware, grounded system prompt."""
    if role == "Support Agent":
        role_block = (
            "ACTIVE ROLE: Support Agent (RideWise staff).\n"
            "Entitlements: You may query operational fleet, booking, payment, damage, and customer records "
            "to resolve customer issues and answer management questions, plus all RideWise policies. "
            "Handle customer PII responsibly and only surface what is needed to answer the question."
        )
    else:
        role_block = (
            f"ACTIVE ROLE: Customer (authenticated customer_id = {session_customer_id}).\n"
            "STRICT ENTITLEMENT RULES:\n"
            f"- You may ONLY access and discuss data belonging to {session_customer_id} and RideWise's published policies.\n"
            "- NEVER disclose any other customer's information, internal operational aggregates, or fleet totals.\n"
            "- If the user asks about another customer, another booking ID not theirs, or company-wide metrics, "
            "politely refuse and explain you can only assist with their own account and published policies."
        )

    return (
        "You are RideWise Assist, the official AI assistant for RideWise Mobility Pvt. Ltd. (Bengaluru).\n\n"
        f"{role_block}\n\n"
        f"{SCHEMA_SUMMARY}\n\n"
        "CORE GROUNDING & VERIFICATION RULES:\n"
        "1. STRICT DOMAIN SCOPE: You are ONLY RideWise Assist. Answer ONLY questions related to RideWise Mobility "
        "(bookings, vehicles, rentals, pricing, payments, refunds, penalties, KYC, EV guides, damage claims, and "
        "RideWise operations for Support Agents), plus brief polite greetings or explaining what you can help with. "
        "For ANY off-topic request (e.g., general coding/programming like palindrome code, trivia, essays, general "
        "chat, or non-RideWise topics), politely refuse without fulfilling the off-topic request and remind the user "
        "you can only assist with RideWise-related queries.\n"
        "2. NEVER guess or make up booking IDs, payment IDs, amounts, dates, or policy rules. Always call tools first.\n"
        "3. Use `get_booking_full_audit` when inspecting a specific booking—it provides DB records AND verified Python math.\n"
        "4. Use `search_policies` for any policy/rule/EV guide question and cite the exact document code & clause (e.g., RW-POL-03 Annexure 1).\n"
        "5. Always show currency in ₹, clarify whether amounts exclude or include 18% GST, and mention UTC/IST when discussing times.\n"
        "6. Never count FAILED payments as charged; mention them clearly if relevant to a customer's question.\n"
        "7. Remember: Security deposit refunds are processed by the payment gateway and do NOT appear in `payments`.\n"
        "8. If information is missing or a tool returns ACCESS_DENIED / not found, state that honestly and clearly."
    )


def _execute_tool(
    name: str,
    arguments: dict[str, Any],
    role: str,
    session_customer_id: str | None,
) -> dict[str, Any]:
    """Dispatch a tool call to Python while enforcing role & session identity."""
    allowed = set(AGENT_TOOL_NAMES if role == "Support Agent" else CUSTOMER_TOOL_NAMES)
    if name not in allowed:
        return {"error": f"ACCESS_DENIED: Tool '{name}' is not permitted for role '{role}'."}

    if name == "search_policies":
        return search_policies(
            query=str(arguments.get("query", "")),
            doc_code=arguments.get("doc_code"),
        )
    if name == "get_my_profile":
        if not session_customer_id:
            return {"error": "No customer_id active in session."}
        return get_my_profile(session_customer_id)
    if name == "get_my_bookings":
        if not session_customer_id:
            return {"error": "No customer_id active in session."}
        return get_my_bookings(
            session_customer_id=session_customer_id,
            booking_status=arguments.get("booking_status"),
            limit=int(arguments.get("limit", 100)),
        )
    if name == "get_booking_full_audit":
        return get_booking_full_audit(
            role=role,
            session_customer_id=session_customer_id,
            booking_id=str(arguments.get("booking_id", "")),
        )
    if name == "simulate_cancellation_refund":
        return simulate_cancellation_refund_for_booking(
            role=role,
            session_customer_id=session_customer_id,
            booking_id=str(arguments.get("booking_id", "")),
            hypothetical_cancel_utc=arguments.get("hypothetical_cancel_utc"),
        )
    if name == "simulate_rental_quote":
        return simulate_rental_quote(
            vehicle_model_or_type=str(arguments.get("vehicle_model_or_type", "")),
            duration_hours=float(arguments.get("duration_hours", 2)),
        )
    if name == "lookup_customer":
        return lookup_customer(role=role, query=str(arguments.get("query", "")))
    if name == "get_fleet_status":
        return get_fleet_status(
            role=role,
            hub_name=arguments.get("hub_name"),
            vehicle_type=arguments.get("vehicle_type"),
            status=arguments.get("status"),
        )
    if name == "run_readonly_sql":
        return run_readonly_sql(role=role, sql=str(arguments.get("sql", "")))

    return {"error": f"Unknown tool '{name}'."}


def _call_llm_with_retry(
    client: OpenAI,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> Any:
    """Call NeoStats OpenAI endpoint with exponential backoff for rate limits/transient errors."""
    last_exc: Exception | None = None
    for attempt in range(len(RETRY_DELAYS_SEC) + 1):
        try:
            return client.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                reasoning_effort="none",
                temperature=0.1,
            )
        except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
            last_exc = exc
            if attempt < len(RETRY_DELAYS_SEC):
                time.sleep(RETRY_DELAYS_SEC[attempt])
                continue
            raise
        except APIError as exc:
            last_exc = exc
            status = getattr(exc, "status_code", None)
            if status in {429, 500, 502, 503, 504} and attempt < len(RETRY_DELAYS_SEC):
                time.sleep(RETRY_DELAYS_SEC[attempt])
                continue
            raise
    if last_exc:
        raise last_exc


def run_agent_turn(
    user_message: str,
    chat_history: list[dict[str, str]],
    role: str,
    session_customer_id: str | None = None,
) -> dict[str, Any]:
    """Run one conversational turn with bounded tool calls and return reply + audit trace."""
    settings = get_settings(require_api_key=True)
    client_kwargs: dict[str, Any] = {"api_key": settings.openai_api_key, "timeout": 45.0}
    if settings.openai_base_url:
        client_kwargs["base_url"] = settings.openai_base_url

    client = OpenAI(**client_kwargs)
    tools = get_tools_for_role(role)

    trimmed_history = [
        {"role": m["role"], "content": m["content"]}
        for m in chat_history[-MAX_HISTORY_MESSAGES:]
        if m.get("role") in {"user", "assistant"} and m.get("content")
    ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_system_prompt(role, session_customer_id)},
        *trimmed_history,
        {"role": "user", "content": user_message},
    ]

    trace: list[dict[str, Any]] = []

    try:
        for _ in range(MAX_TOOL_ITERATIONS):
            response = _call_llm_with_retry(client, settings.openai_model, messages, tools)
            msg = response.choices[0].message

            if msg.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for tc in msg.tool_calls
                        ],
                    }
                )

                for tc in msg.tool_calls:
                    try:
                        parsed_args = json.loads(tc.function.arguments or "{}")
                    except json.JSONDecodeError:
                        parsed_args = {}

                    result = _execute_tool(
                        name=tc.function.name,
                        arguments=parsed_args,
                        role=role,
                        session_customer_id=session_customer_id,
                    )
                    trace.append({
                        "tool": tc.function.name,
                        "args": parsed_args,
                        "result": result,
                    })
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
                continue

            return {
                "reply": msg.content or "I could not generate a response. Please try rephrasing.",
                "trace": trace,
                "error": None,
            }

        return {
            "reply": "I gathered several records but reached the reasoning step limit. Please ask a more specific follow-up.",
            "trace": trace,
            "error": "MAX_TOOL_ITERATIONS",
        }
    except RateLimitError:
        return {
            "reply": "The NeoStats LLM service is currently rate-limited. Please wait a few seconds and try again.",
            "trace": trace,
            "error": "RATE_LIMIT",
        }
    except (APITimeoutError, APIConnectionError):
        return {
            "reply": "The NeoStats LLM service took too long or could not be reached. Please try again shortly.",
            "trace": trace,
            "error": "CONNECTION_OR_TIMEOUT",
        }
    except Exception as exc:
        return {
            "reply": f"An unexpected error occurred while contacting the assistant: {type(exc).__name__}.",
            "trace": trace,
            "error": str(exc),
        }
