# Expense Claim Checker (Track A — LLM / RAG)

Automated corporate expense claim auditor that extracts bill fields, enforces cross-claim & duplicate rules in PostgreSQL, retrieves numbered reimbursement policy rules via Hybrid RAG (BM25 + Dense Embeddings + RRF), and outputs an auditable `approve` / `reject` / `needs_more_info` decision.

## Architecture Overview
1. **Extraction (`src/extractor.py`)**: Extracts text from PDFs (`pymupdf`) or raw text and parses structured fields (`vendor`, `bill_number`, `bill_date`, `amount`, `category`, `gst_number`, `bill_time`) via Groq + `instructor` (with deterministic regex fallback).
2. **SQL Rule Enforcement (`src/rules_sql.py` — Person 1 / `RulesBackend` protocol)**: Enforces duplicate-bill blocking via PostgreSQL `UNIQUE` index and cross-claim daily meal caps via `SUM() OVER (PARTITION BY employee_id, bill_date)`.
3. **Hybrid Policy RAG & Grounding (`src/retriever.py`, `src/decider.py`)**: Retrieves top-k rules from `data/policy.md` using `BM25Okapi` + `sentence-transformers` fused with Reciprocal Rank Fusion (RRF), then validates rule citations with `CitationValidator`.
4. **Serving (`src/api/main.py`)**: FastAPI service exposing `/health`, `/version`, `/policy/rules`, and `/claims/evaluate`.

## Quickstart
```bash
cp .env.example .env
# Add your GROQ_API_KEY in .env (optional: falls back to deterministic parser if unset)
uvicorn src.api.main:app --reload
```

## Running Tests
```bash
python -m unittest discover -s tests -v
```

## Documentation
- [Architecture](docs/architecture.md)
- [API Reference](docs/api.md)
- [Runbook](docs/runbook.md)
- [AI Usage Log](AI_USAGE.md)

## Team Ownership
- **Person 1 (Data Layer, PostgreSQL & Evaluation):** Docker/Postgres setup, `sql/schema.sql`, `sql/indexes.sql`, 50k `claims_history` seeding, `EXPLAIN ANALYZE` query plans, `src/rules_sql.py`, `src/evaluate.py`, `DATA.md`, `docs/data_model.md`.
- **Person 2 (AI/RAG Pipeline, FastAPI & Testing):** `data/policy.md`, `src/schemas.py`, `src/extractor.py`, `src/retriever.py`, `src/decider.py`, `src/api/main.py`, `tests/test_pipeline.py`, `README.md`, `AI_USAGE.md`, `docs/`.
