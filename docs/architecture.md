# Architecture

## System Diagram

![Expense Claim Checker System Architecture](architecture_diagram.svg)

## Pipeline Flow
1. **Input**: `EvaluateRequest` containing `ClaimForm` metadata and either `bill_text` or `bill_pdf_base64`.
2. **Extraction (`src/extractor.py`)**:
   - PDFs are decoded via `pymupdf`.
   - `BillExtractor` calls Groq (`openai/gpt-oss-20b`) with `instructor` to populate `ExtractedBill`, falling back to `regex_fallback_extract` if no API key is set.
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
