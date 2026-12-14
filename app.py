"""Streamlit chat UI for RideWise Assist."""

from __future__ import annotations

import json
import streamlit as st

from src.agent import run_agent_turn
from src.db import validate_customer_id

st.set_page_config(page_title="RideWise Assist", page_icon="🛵", layout="wide")


def _reset_conversation() -> None:
    st.session_state.messages = []


def main() -> None:
    st.title("🛵 RideWise Assist")
    st.caption("Conversational AI assistant grounded in RideWise's operational database and policy documents.")

    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "active_identity" not in st.session_state:
        st.session_state.active_identity = None

    with st.sidebar:
        st.header("Session Controls")
        role = st.radio("Select Role", options=["Customer", "Support Agent"], index=0)

        customer_id: str | None = None
        customer_info = None

        if role == "Customer":
            raw_cid = st.text_input("Customer ID", value="CUST0001", placeholder="e.g. CUST0001")
            customer_id = raw_cid.strip().upper()
            if customer_id:
                customer_info = validate_customer_id(customer_id)
                if customer_info:
                    st.success(
                        f"**{customer_info['full_name']}** (`{customer_info['customer_id']}`)\n\n"
                        f"Tier: `{customer_info['customer_tier']}` · KYC: `{customer_info['kyc_status']}`"
                    )
                else:
                    st.error(f"Customer ID `{customer_id}` was not found in `ridewise.db`.")
            else:
                st.warning("Enter a valid `customer_id` to start a Customer session.")
        else:
            st.info("**Support Agent Session**\n\nOperational queries across customers, fleet, bookings, and policies enabled.")

        identity_key = (role, customer_id if role == "Customer" else "AGENT")
        if st.session_state.active_identity is not None and st.session_state.active_identity != identity_key:
            _reset_conversation()
        st.session_state.active_identity = identity_key

        st.divider()
        if st.button("🔄 Start New Conversation", use_container_width=True):
            _reset_conversation()
            st.rerun()

        st.divider()
        st.markdown("**Sample Prompts**")
        if role == "Customer":
            st.caption(
                "- *Show my recent bookings*\n"
                "- *Why wasn't I charged a late fee on B-0001?*\n"
                "- *What happens if I return an EV at 8% battery?*\n"
                "- *How much is a 10-hour Ather 450X rental?*"
            )
        else:
            st.caption(
                "- *How many damage claims are DISPUTED and their total assessed cost?*\n"
                "- *Which vehicles are in MAINTENANCE right now?*\n"
                "- *Audit booking B-0002 payments and any failed retries.*\n"
                "- *How many customers are in Bengaluru?*"
            )

    session_ready = (role == "Support Agent") or (customer_info is not None)

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant" and msg.get("trace"):
                with st.expander(f"🔍 Sources & Verification ({len(msg['trace'])} tool check(s))"):
                    for idx, step in enumerate(msg["trace"], start=1):
                        st.markdown(f"**{idx}. `{step['tool']}`** — args: `{json.dumps(step['args'])}`")
                        st.json(step["result"])

    if not session_ready:
        st.info("Please enter a valid Customer ID in the sidebar to begin chatting.")
        return

    prompt = st.chat_input("Ask RideWise Assist a question...")
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            with st.spinner("Checking records & policies..."):
                history_for_llm = [
                    {"role": m["role"], "content": m["content"]}
                    for m in st.session_state.messages[:-1]
                ]
                outcome = run_agent_turn(
                    user_message=prompt,
                    chat_history=history_for_llm,
                    role=role,
                    session_customer_id=customer_id,
                )

            st.markdown(outcome["reply"])
            if outcome.get("trace"):
                with st.expander(f"🔍 Sources & Verification ({len(outcome['trace'])} tool check(s))"):
                    for idx, step in enumerate(outcome["trace"], start=1):
                        st.markdown(f"**{idx}. `{step['tool']}`** — args: `{json.dumps(step['args'])}`")
                        st.json(step["result"])

        st.session_state.messages.append(
            {
                "role": "assistant",
                "content": outcome["reply"],
                "trace": outcome.get("trace", []),
            }
        )


if __name__ == "__main__":
    main()
