# Expense Claim Checker (Track A — LLM / RAG)

Automated corporate expense claim auditor that extracts bill fields from PDFs or text, enforces cross-claim and duplicate-bill rules in PostgreSQL, retrieves numbered reimbursement policy rules via Hybrid RAG (BM25 + Dense Embeddings + RRF), and returns an auditable `approve`, `reject`, or `needs_more_info` decision.

## Architecture

![Expense Claim Checker System Architecture](docs/architecture_diagram.svg)

```mermaid
flowchart TD
    subgraph OFFLINE["Offline Data, Seeding & Evaluation"]
        GEN["scripts/generate_data.py (seed=42)"]
        DEV["data/dev_claims.jsonl (65 claims)"]
        TEST["data/sealed_test.jsonl (35 sealed claims)"]
        HIST["50,000 claims_history rows"]
        SEED["scripts/seed_db.py"]
        BENCH["scripts/benchmark_queries.py (EXPLAIN ANALYZE)"]
        EVAL["src/evaluate.py (Baseline vs ClaimDecider)"]
        PREDS["predictions.csv"]

        GEN --> DEV
        GEN --> TEST
        GEN --> HIST
        HIST --> SEED
        DEV --> EVAL
        TEST --> EVAL
        EVAL --> PREDS
    end

    subgraph API["FastAPI Service (src/api/main.py)"]
        EP_EVAL["POST /claims/evaluate"]
        EP_HEALTH["GET /health"]
        EP_VER["GET /version (git SHA + LLM model)"]
        EP_RULES["GET /policy/rules"]
    end

    subgraph EXTRACT["Extraction & Guards (src/extractor.py, src/decider.py)"]
        INPUT["EvaluateRequest: ClaimForm + bill_text / bill_pdf_base64"]
        PDF["pymupdf (PDF text extraction)"]
        LLM_EXT["Groq (openai/gpt-oss-20b) + instructor (ExtractedBill)"]
        REGEX["regex_fallback_extract (offline/rate-limit fallback)"]
        MISSING["find_missing_fields -> needs_more_info (Rule 5.1)"]
        DATE_CHK["Travel Date Window Check -> reject (Rule 4.2)"]

        INPUT --> PDF --> LLM_EXT
        INPUT --> LLM_EXT
        LLM_EXT -.->|fallback| REGEX
        LLM_EXT --> MISSING
        REGEX --> MISSING
        MISSING -->|all required fields present| DATE_CHK
    end

    subgraph RAG["Hybrid Policy RAG & Grounding (src/retriever.py, src/decider.py)"]
        POLICY["data/policy.md (numbered rules)"]
        BM25["rank-bm25 (BM25Okapi lexical search)"]
        EMB["sentence-transformers (all-MiniLM-L6-v2)"]
        RRF["reciprocal_rank_fusion (RRF, k=60) -> Top-4 Rules"]
        LLM_DEC["Groq (openai/gpt-oss-20b) + instructor (DecisionOutput)"]
        CITE["CitationValidator (up to 3 retries) + deterministic fallback"]

        POLICY --> BM25
        POLICY --> EMB
        BM25 --> RRF
        EMB --> RRF
        RRF --> LLM_DEC --> CITE
    end

    subgraph DB["PostgreSQL 16 (docker-compose.yml, sql/schema.sql, src/rules_sql.py)"]
        PG_DUP["bills: UNIQUE (vendor, bill_number, bill_date, amount) -> Rule 5.2"]
        PG_CAP["SQL Window Function: SUM(amount) OVER (PARTITION BY employee_id, bill_date) -> Rule 1.1"]
        PG_AUDIT["ACID Transaction: decisions + audit_logs"]
        PG_HIST["claims_history (50k rows + emp_date & dedup indexes)"]
    end

    EP_EVAL --> INPUT
    DATE_CHK --> PG_DUP
    PG_DUP -->|not duplicate| PG_CAP
    PG_CAP -->|within ₹800/day cap| RRF
    CITE --> PG_AUDIT
    PG_AUDIT --> EP_EVAL

    SEED --> PG_HIST
    PG_HIST --> BENCH
    EVAL --> EXTRACT
    EVAL --> PG_DUP
```

## Project Structure

```text
Tricode-Valuehealth/
├── .github/
│   └── workflows/
│       └── ci.yml                   # GitHub Actions CI running unit & API smoke tests
├── data/
│   ├── dev_claims.jsonl             # Labelled dev set (65 synthetic claims)
│   ├── policy.md                    # Numbered company reimbursement policy
│   └── sealed_test.jsonl            # Held-out sealed test set (35 claims, split before tuning)
├── docs/
│   ├── api.md                       # FastAPI endpoint specifications
│   ├── architecture.md              # Pipeline flow and system diagram
│   ├── data_model.md                # Schema rationale, EXPLAIN ANALYZE & 50M partitioning design
│   ├── evaluation.md                # Dev/sealed-test metrics & error analysis
│   ├── known_limitations.md         # Current system constraints & trade-offs
│   └── runbook.md                   # Setup, run, test, and troubleshooting guide
├── scripts/
│   ├── benchmark_queries.py         # Runs EXPLAIN ANALYZE before/after sql/indexes.sql on 50k rows
│   ├── generate_data.py             # Seeded generator for dev, sealed test & 50k history CSV
│   └── seed_db.py                   # Loads policy rules, 50k history & dev claims into Postgres
├── sql/
│   ├── indexes.sql                  # Composite B-tree indexes verified by query plans
│   └── schema.sql                   # Relational schema with CHECK & UNIQUE constraints
├── src/
│   ├── api/
│   │   ├── __init__.py
│   │   └── main.py                  # FastAPI app (/health, /version, /policy/rules, /claims/evaluate)
│   ├── __init__.py
│   ├── config.py                    # Pydantic BaseSettings loaded from .env
│   ├── decider.py                   # ClaimDecider orchestrator & CitationValidator retry loop
│   ├── evaluate.py                  # Baseline vs ClaimDecider evaluation & error analysis
│   ├── extractor.py                 # PyMuPDF + Groq/Instructor extractor with regex fallback
│   ├── retriever.py                 # Hybrid policy RAG (BM25 + SentenceTransformers + RRF)
│   ├── rules_sql.py                 # PostgresRulesBackend (window-function cap, dedup & ACID tx)
│   └── schemas.py                   # Shared Pydantic v2 contracts
├── tests/
│   ├── __init__.py
│   ├── test_data_layer.py           # Unit tests for SQL rules, split integrity & baseline
│   └── test_pipeline.py             # Unit & FastAPI smoke tests for extraction, RAG & API
├── .env.example                     # Environment variable template (no secrets)
├── .gitignore                       # Ignores .env, caches, and generated claims_history.csv
├── AI_USAGE.md                      # AI coding tools used & 3 caught agent mistakes
├── DATA.md                          # Synthetic data generation, fields, biases & split docs
├── docker-compose.yml               # PostgreSQL 16 (pgvector/pgvector:pg16) on port 5433
├── predictions.csv                  # Sealed test-set predictions generated by evaluate.py
├── README.md                        # Project overview, setup, results & documentation index
└── requirements.txt                 # Pinned Python dependencies
```

## Setup & Installation

### Prerequisites
- Python 3.11+
- Docker Desktop (for PostgreSQL 16 `pgvector/pgvector:pg16` on port `5433`)

### 1. Install Dependencies & Configure Environment
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Set your free-tier GROQ_API_KEY in .env (falls back to deterministic mode only if unset or rate-limited)
```

### 2. Start PostgreSQL, Generate Data & Seed Database
```bash
docker compose up -d
python scripts/generate_data.py
python scripts/seed_db.py
```

### 3. Run Query-Plan Benchmarks (`EXPLAIN ANALYZE` on 50,000 rows)
PostgreSQL 16 was chosen for `CHECK` constraints, `UNIQUE` duplicate-bill enforcement (`uq_bills_dedup`), SQL window-function meal caps (`SUM() OVER`), and atomic `decisions` + `audit_logs` transactions. Only the two indexes used by our core queries are created:
```bash
python scripts/benchmark_queries.py
```
- **Employee + Date Range (`idx_claims_history_emp_date`)**: `Seq Scan` **3.758 ms** -> `Bitmap Index Scan` **0.077 ms**
- **Duplicate Check (`idx_claims_history_dedup`)**: `Seq Scan` **5.051 ms** -> `Index Scan` **0.043 ms**

### 4. Run Evaluation & Generate Predictions
```bash
python -m src.evaluate --use-postgres
```

### 5. Start the FastAPI Server
```bash
uvicorn src.api.main:app --reload
```
Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

### 6. Run Automated Tests
```bash
python -m unittest discover -s tests -v
```

## Results Summary
Evaluated on `data/dev_claims.jsonl` (65 claims) and `data/sealed_test.jsonl` (35 claims, sealed before tuning):
- **Dev Set (65 claims)**: Baseline `70.77%` decision accuracy -> `ClaimDecider` **`92.31%`** (live Groq + fallback) / **`100.00%`** (deterministic mode)
- **Sealed Test Set (35 claims)**: Baseline `65.71%` decision accuracy -> `ClaimDecider` **`100.00%`** (outputs written to `predictions.csv`)

## Documentation
- [Architecture](docs/architecture.md)
- [Data Model & Query Plans](docs/data_model.md)
- [Evaluation & Error Analysis](docs/evaluation.md)
- [Known Limitations](docs/known_limitations.md)
- [Data Generation & Split (DATA.md)](DATA.md)
- [API Reference](docs/api.md)
- [Runbook](docs/runbook.md)
- [AI Usage Log](AI_USAGE.md)

## Contributors
- **Harish Veylan Palanisamy (`Harvey-08`)**: Shared Pydantic schemas and config (`src/schemas.py`, `src/config.py`), numbered reimbursement policy (`data/policy.md`), PDF/LLM bill extractor (`src/extractor.py`), Hybrid RAG retriever (`src/retriever.py`), decision engine & `CitationValidator` (`src/decider.py`), FastAPI endpoints (`src/api/main.py`), unit & API smoke tests (`tests/test_pipeline.py`), CI workflow (`.github/workflows/ci.yml`), and documentation (`README.md`, `AI_USAGE.md`, `docs/`).
- **Killana Pavan Kumar (`PavanKumarKillana`)**: Docker PostgreSQL setup (`docker-compose.yml`), relational schema & constraints (`sql/schema.sql`), query-plan-verified indexes (`sql/indexes.sql`), seeded synthetic data & sealed test split (`scripts/generate_data.py`), DB loader & `EXPLAIN ANALYZE` benchmarks (`scripts/seed_db.py`, `scripts/benchmark_queries.py`), `PostgresRulesBackend` (`src/rules_sql.py`), evaluation & `predictions.csv` (`src/evaluate.py`), data-layer tests (`tests/test_data_layer.py`), `DATA.md`, and `docs/data_model.md`.
