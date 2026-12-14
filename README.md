# Expense Claim Checker (Track A — LLM / RAG)

Automated corporate expense claim auditor that extracts bill fields from PDFs or text, enforces cross-claim and duplicate-bill rules in PostgreSQL, retrieves numbered reimbursement policy rules via Hybrid RAG (BM25 + Dense Embeddings + RRF), and returns an auditable `approve`, `reject`, or `needs_more_info` decision.

## Architecture Overview
1. **Extraction (`src/extractor.py`)**: Extracts text from PDFs (`pymupdf`) or raw text and parses structured fields (`vendor`, `bill_number`, `bill_date`, `amount`, `category`, `gst_number`, `bill_time`) via Groq + `instructor` (with deterministic regex fallback).
2. **SQL Rule Enforcement (`src/rules_sql.py`)**: Enforces duplicate-bill blocking via PostgreSQL `UNIQUE` constraint (`uq_bills_dedup`) and cross-claim daily meal caps via `SUM(b.amount) OVER (PARTITION BY c.employee_id, b.bill_date)` inside ACID transactions.
3. **Hybrid Policy RAG & Grounding (`src/retriever.py`, `src/decider.py`)**: Retrieves top-k rules from `data/policy.md` using `BM25Okapi` + `sentence-transformers` fused with Reciprocal Rank Fusion (RRF), then validates rule citations with `CitationValidator`.
4. **Serving (`src/api/main.py`)**: FastAPI service exposing `GET /health`, `GET /version`, `GET /policy/rules`, and `POST /claims/evaluate`.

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

## Known Limitations
- Free-tier Groq API keys have daily request limits (RPD); when rate-limited, `BillExtractor` and `ClaimDecider` fall back to deterministic regex/rule evaluation.
- Synthetic bills are text-based; scanned image-only PDFs without embedded text require OCR before `pymupdf` extraction.
- `ENABLE_SEMANTIC_EMBEDDINGS=true` downloads `all-MiniLM-L6-v2` on first run; set `ENABLE_SEMANTIC_EMBEDDINGS=false` for offline BM25-only retrieval.

## Documentation
- [Architecture](docs/architecture.md)
- [Data Model & Query Plans](docs/data_model.md)
- [Data Generation & Split (DATA.md)](DATA.md)
- [API Reference](docs/api.md)
- [Runbook](docs/runbook.md)
- [AI Usage Log](AI_USAGE.md)
