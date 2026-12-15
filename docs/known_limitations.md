# Known Limitations

1. **Free-Tier LLM Rate Limits:** Groq free-tier models enforce daily request limits (e.g., 100 RPD on `openai/gpt-oss-20b`). When rate-limited or unconfigured, `BillExtractor` and `ClaimDecider` fall back to `regex_fallback_extract` and deterministic policy rules.
2. **Text-Based PDFs Only:** `pymupdf` extracts embedded text from PDFs. Scanned image-only receipts require an OCR pre-processing step before extraction.
3. **Synthetic Data Distribution:** Dev, sealed test, and `claims_history` datasets are synthetically generated (`seed=42`) to mirror realistic messy cases (missing GST, duplicates, multi-meal caps), but do not cover arbitrary real-world vendor invoice layouts.
4. **Offline Embedding Mode:** Setting `ENABLE_SEMANTIC_EMBEDDINGS=true` downloads `all-MiniLM-L6-v2` from HuggingFace on first run; offline environments should set `ENABLE_SEMANTIC_EMBEDDINGS=false` to use BM25-only policy retrieval.
5. **Single-Day Scale Scope:** `claims_history` is benchmarked at 50,000 rows without live partitioning; declarative monthly `RANGE` partitioning is documented in [data_model.md](data_model.md) for 50M-row scale.
