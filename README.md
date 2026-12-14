# RideWise Assist

A production-oriented conversational AI assistant for **RideWise Mobility Pvt. Ltd.** (Bengaluru), built to answer questions from **customers** and **support agents** using RideWise's operational SQLite database (`src/ridewise.db`) and policy documents.

---

## Key Capabilities

- **Role-Aware Access Control:**
  - **Customer** (authenticated by `customer_id`, e.g., `CUST0001`): Can view only their **own** bookings, payments, damage reports, quotes, and RideWise's published policies. Cross-customer queries and internal aggregates are blocked in Python.
  - **Support Agent**: Can query cross-customer operations, fleet inventory, damage claims, and run validated read-only SQL aggregations alongside policy lookups.
- **Deterministic Policy & Billing Math:** Rental pricing, security deposits, Cancellation Policy v1 vs. v2 (UTC/IST boundary), late return fees (`GOLD` 30-minute cliff grace), EV low-battery fees, and 18% GST are computed in Python (`src/calculators.py`) rather than LLM mental math.
- **Complete Policy Coverage (Including Scanned Annexures):** Transcribes all 5 policy documents (`RW-POL-01` to `RW-POL-05`), including the scanned-image tables (`RW-POL-03 Annexure 1`, `RW-POL-04 Annexure A`, and `RW-POL-05` diagrams), into a fast structured knowledge base (`src/policy_kb.py`).
- **Transparency & Verification:** Every assistant reply includes an expandable **Sources & Verification** panel showing the exact tool calls, SQL results, policy clauses, and calculations used.
- **Resilience & Guardrails:** Read-only SQLite URI mode (`?mode=ro`), SQL statement validation, strict RideWise domain scope (refuses off-topic requests), and exponential backoff retries for API rate limits.

---

## Quick Setup (< 5 Minutes)

### Prerequisites
- Python **3.10+** (tested on Python 3.12)
- NeoStats-provided OpenAI API key (`gpt-6-luna`)

### 1. Clone the Repository
```bash
git clone https://github.com/Kathir-03/NeoStats.git
cd NeoStats
```

### 2. Create a Virtual Environment & Install Dependencies
**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and add your NeoStats-provided credentials:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

Edit `.env`:
```env
OPENAI_API_KEY=your_neostats_api_key_here
OPENAI_MODEL=gpt-6-luna
# Optional: set if NeoStats provides a custom base URL
# OPENAI_BASE_URL=

# Optional: path to ridewise.db (auto-detected at ./src/ridewise.db if omitted)
# DB_PATH=./src/ridewise.db
```

> **Note:** `src/ridewise.db` is included in `src/` and auto-detected by `src/config.py`. Never commit your `.env` file.

### 4. Run Automated Tests (Optional Sanity Check)
```bash
pytest -v
```
All 15 unit tests (calculators, UTC/IST boundary, `GOLD` grace cliff, policy KB, and role/SQL security guardrails) run offline without using LLM API quota.

### 5. Launch the Application
```bash
streamlit run app.py
```
Open the local URL printed by Streamlit (typically `http://localhost:8501`).

---

## Using the Interface

1. **Select a Role in the Sidebar:**
   - **Customer:** Enter a valid `customer_id` (e.g., `CUST0001`, `CUST0002`). The sidebar validates the ID and displays the customer's name, tier, and KYC status.
   - **Support Agent:** Enables fleet, customer lookup, and read-only SQL operational queries.
2. **Chat & Verify:** Ask questions in the chat box and expand **Sources & Verification** beneath any answer to inspect the grounded database rows, calculator outputs, and policy citations.
3. **New Conversation:** Click **Start New Conversation** (or switch roles / `customer_id`) at any time to clear session context cleanly.

---

## Architecture Overview

```mermaid
flowchart TB
    UI["Streamlit Chat UI (app.py)<br/>Role Switcher · Customer ID · New Conversation · Sources Expander"]

    subgraph AgentLayer["Orchestrator & Guardrails (src/agent.py)"]
        Prompt["Role-Aware System Prompt<br/>Domain Scope + Schema + UTC/IST Rules"]
        Filter["Role Tool Filter (get_tools_for_role)<br/>Omits Agent SQL tools for Customers"]
        Loop["Bounded Tool-Calling Loop (gpt-6-luna)<br/>reasoning_effort='none' · Exponential Backoff"]
    end

    subgraph DomainLayer["Verified Domain Tools"]
        KB["Policy Knowledge Base (src/policy_kb.py)<br/>RW-POL-01 to 05 + Scanned Annexures"]
        Calc["Deterministic Calculators (src/calculators.py)<br/>Rental · Deposit · v1/v2 Refund · Late Fee · EV · GST"]
        DB["Read-Only DB & Security Layer (src/db.py)<br/>SQLite ?mode=ro · Ownership Check · SQL Validator"]
    end

    Data[("src/ridewise.db<br/>5 Tables (Read-Only)")]

    UI --> Prompt --> Loop
    Filter --> Loop
    Loop <--> KB
    Loop <--> DB
    DB --> Calc
    DB --> Data
    Loop --> UI
```

### Design Highlights

1. **Code-Enforced Entitlements (Defense in Depth):**
   - `get_tools_for_role("Customer")` physically omits `run_readonly_sql`, `lookup_customer`, and `get_fleet_status` from the OpenAI `tools` payload.
   - `_execute_tool` injects `session_customer_id` from Streamlit's session state (never from LLM arguments), and `get_booking_full_audit` rejects mismatched bookings with `ACCESS_DENIED`.
   - Support Agent SQL passes through `run_readonly_sql`, which strips comments, enforces single `SELECT`/`WITH` statements, blocks write/admin keywords, caps output at 200 rows, and connects via SQLite URI `?mode=ro`.
2. **UTC ↔ IST & Accounting Edge-Case Handling:**
   - All `ridewise.db` timestamps are UTC; `src/config.py` encodes the Policy v2 cutoff (`1 July 2026 00:00 IST` = `2026-06-30 18:30:00 UTC`).
   - `get_booking_full_audit` excludes `FAILED` payment retries from paid totals, keeps `REFUND` rows separate, and surfaces `RW-POL-01 Clause 5.3` (deposit refunds are handled by the gateway and do not appear in `payments`).
3. **Structured Policy Retrieval Over Naive PDF Chunking:**
   - Critical tables in `RW-POL-03 Annexure 1` and `RW-POL-04 Annexure A` are scanned images in the source PDFs. Storing transcribed, clause-indexed sections in `src/policy_kb.py` guarantees 100% table fidelity, zero embedding calls, and exact policy citations.

---

## Project Structure

```text
.
├── app.py                  # Streamlit chat interface
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template (no secrets)
├── .gitignore              # Excludes .env, .venv, and local hackathon source pack
├── README.md               # Setup, usage, and architecture documentation
├── src/
│   ├── __init__.py
│   ├── config.py           # Env loading, DB path resolution, UTC/IST & tax constants
│   ├── policy_kb.py        # Structured policy clauses (incl. scanned annexures)
│   ├── calculators.py      # Deterministic rental, refund, late fee, EV, and GST math
│   ├── db.py               # Read-only SQLite access, ownership checks, SQL guardrails
│   ├── agent.py            # OpenAI gpt-6-luna tool-calling loop & retry handling
│   └── ridewise.db         # RideWise operational SQLite database (read-only)
└── tests/
    └── test_core.py        # 15 unit tests for calculators, policy KB, and security
```
