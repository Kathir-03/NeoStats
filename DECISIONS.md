# Design Decisions & Engineering Reflection (`RideWise Assist`)

*(About one page answering the four required design questions.)*

---

## 1. Three Most Important Design Decisions — and Why

1. **Deterministic Python Calculators + Composite Audit Tool (`src/calculators.py` & `get_booking_full_audit`)**
   - **Decision:** All billing, refund, penalty, GST, and timezone math runs in deterministic, unit-tested Python functions rather than LLM mental arithmetic. `get_booking_full_audit` combines the database lookup (`bookings`, `customers`, `vehicles`, `payments`, `damage_reports`) with all policy calculations in a single tool call.
   - **Why:** Correctness carries 30% of the evaluation weight. Real edge cases—such as comparing UTC `booked_at` against the `2026-06-30 18:30:00 UTC` (`1 July 2026 00:00 IST`) Policy v2 cutoff, the `GOLD` 30-minute cliff grace rule (charging full lateness from minute 1 once >30 min), excluding `FAILED` payment retries, and keeping 0% GST on deposits—are error-prone for an LLM alone. Bundling them into one composite tool also reduces API round-trips under rate limits.

2. **Code-Enforced Entitlement Boundaries (`src/agent.py` & `src/db.py`)**
   - **Decision:** Customer vs. Support Agent permissions are enforced in Python rather than relying solely on system-prompt instructions.
   - **Why:** Prompt-only access control fails against prompt injection. We enforce two structural walls: (a) `get_tools_for_role("Customer")` omits `run_readonly_sql`, `lookup_customer`, and `get_fleet_status` from the OpenAI `tools` payload entirely; and (b) `_execute_tool` injects `session_customer_id` from Streamlit's session state (never from LLM arguments), while `get_booking_full_audit` rejects cross-customer lookups with `ACCESS_DENIED`. SQLite is also opened in read-only URI mode (`?mode=ro`), and Support Agent SQL passes regex/keyword/row-limit validation.

3. **Structured Clause-Level Policy KB Including Scanned Annexures (`src/policy_kb.py`)**
   - **Decision:** Store all 5 policy documents (`RW-POL-01` to `RW-POL-05`)—including transcribed content from scanned-image tables and visual diagrams—as structured clauses queried via `search_policies`, instead of runtime PDF chunking + vector embeddings.
   - **Why:** Inspecting the source PDFs revealed that `RW-POL-03 Annexure 1` (v2 refund slabs) and `RW-POL-04 Annexure A` (tier grace periods) are embedded as scanned images that standard text extractors miss, and `RW-POL-05` uses visual diagrams for charging steps and battery zones. Clause-level retrieval preserves tables intact, guarantees exact policy citations, requires zero embedding API calls, and avoids mixing v1/v2 slabs.

---

## 2. Alternatives Considered and Rejected

- **Vector RAG (`pypdf` + FAISS/Chroma + Embeddings):** Rejected because runtime text extraction skips the scanned Annexure tables, fixed-size chunking splits rate tables mid-row, and semantic similarity can confuse Policy v1 and v2 clauses.
- **Unrestricted Text-to-SQL for Both Roles:** Rejected because giving Customers raw SQL (even with prompt rules or naive regex `WHERE` injection) risks cross-customer data leaks via subqueries or prompt injection.
- **Multi-Agent Framework (LangGraph / LangChain):** Rejected for a tight build window because hidden planner/router layers add extra LLM calls per turn (worsening rate-limit exposure) and reduce transparency compared to a direct ~150-line OpenAI tool-calling loop (where discovering `gpt-6-luna`'s `reasoning_effort="none"` requirement was immediate).

---

## 3. Where the Assistant Currently Fails or Behaves Poorly

1. **Keyword-Only Policy Matching:** `search_policies` uses token/keyword scoring. Unfamiliar synonyms outside the indexed keywords can lower retrieval rank (though the small 12-clause corpus limits impact).
2. **Raw-Schema Reliance in Support Agent SQL:** `run_readonly_sql` queries raw tables directly rather than pre-cleaned SQL views, so analytical queries rely on the LLM remembering conventions like `payment_status = 'SUCCESS'` and `'Bengaluru'`/`'Bangalore'`, and unaggregated dumps of large tables (`bookings`: 1,800 rows; `payments`: 3,289 rows) truncate at 200 rows.
3. **No Bulk Multi-Booking Audit Tool for Customers:** `get_booking_full_audit` evaluates one booking at a time, whereas repeat customers in `ridewise.db` have up to 57 bookings. Aggregating fees across all historical bookings for a heavy repeat customer can hit the `MAX_TOOL_ITERATIONS = 6` safety cap.
4. **Ephemeral Session Memory:** Chat history lives only in Streamlit's `st.session_state`; refreshing the browser clears the conversation.

---

## 4. What Would Be Built Next With One More Week

1. **Bulk Customer Summary Tool (`audit_all_my_bookings`):** Aggregate rental spend, penalties, and claims across all bookings of a customer in one deterministic call.
2. **Hybrid Semantic + Keyword Retrieval:** Add lightweight local embeddings alongside keyword matching so `src/policy_kb.py` scales cleanly if RideWise grows from 5 to 100+ policy documents.
3. **Automated Golden Evaluation Harness:** Build a CI suite of 40+ real Customer, Support Agent, and adversarial prompt-injection test cases scored automatically for correctness and refusal accuracy.
4. **SQL Normalization Views & Self-Repair:** Pre-normalized SQLite read views (handling city spelling aliases and UTC/IST columns) plus structured SQL error hints and persistent chat logging.
