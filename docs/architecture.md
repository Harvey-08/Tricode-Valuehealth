# Architecture

## System Diagram

![Expense Claim Checker System Architecture](architecture_diagram.svg)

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

## Pipeline Flow
1. **Input**: `EvaluateRequest` containing `ClaimForm` metadata and either `bill_text` or `bill_pdf_base64`.
2. **Extraction (`src/extractor.py`)**:
   - PDFs are decoded via `pymupdf`.
   - `BillExtractor` calls Groq (`llama-3.1-8b-instant`) with `instructor` to populate `ExtractedBill`, falling back to `regex_fallback_extract` if no API key is set.
3. **Deterministic Checks (`src/decider.py`)**:
   - `find_missing_fields` checks for missing/invalid `vendor`, `bill_date`, `amount`, `category`, or `gst_number` -> routes to `needs_more_info` (`Rule 5.1`).
   - `RulesBackend.check_duplicate_and_insert` blocks duplicate bills (`Rule 5.2`).
   - `RulesBackend.get_daily_meal_total` enforces the ₹800/day cumulative meal cap (`Rule 1.1`).
   - Travel date window check validates `travel_start <= bill_date <= travel_end` (`Rule 4.2`).
4. **Hybrid RAG & Citation Grounding (`src/retriever.py`, `src/decider.py`)**:
   - `HybridPolicyRetriever` combines `BM25Okapi` and `SentenceTransformer` (`all-MiniLM-L6-v2`) rankings via Reciprocal Rank Fusion (RRF, `k=60`).
   - `CitationValidator` verifies the cited `rule_id` is in the retrieved rule set (up to 2 retries).
5. **Audit Persistence**:
   - `RulesBackend.save_decision_and_audit` persists the decision and audit metadata.
