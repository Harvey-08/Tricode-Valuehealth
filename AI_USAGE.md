# AI Usage Log

## Tools & Agents Used
- **Antigravity / AI Coding Agent**: Used for scaffolding schemas, PDF/text bill extractor, Hybrid RAG retriever, FastAPI endpoints, PostgreSQL backend, and automated tests.

## 3 Places Where the AI Agent Was Wrong (and How We Caught It)
1. **Test runner assumption**: The agent initially wrote `pytest`-only tests and ran `python -m pytest`, which failed because `pytest` was not installed in the local Python environment. Caught by running the suite and refactoring `tests/test_pipeline.py` to `unittest.TestCase` (compatible with both `unittest` and `pytest`).
2. **Default Groq model & Postgres seed collision**: The agent defaulted to `llama-3.1-8b-instant` (which returned `404 model_not_found` on our Groq API key) and `src/evaluate.py --use-postgres` collided with previously seeded dev claims on `uq_bills_dedup`. Caught by running live integration against Groq + Docker Postgres, switching to `openai/gpt-oss-20b`, and truncating `claims` before evaluation runs.
3. **Return type annotation mismatch in `src/evaluate.py`**: `evaluate_dataset` was annotated as returning a 2-tuple (`tuple[dict[str, float], list[dict[str, Any]]]`) while returning 3 values (`metrics, errors, predictions`), causing type-checker errors at both call sites. Caught in IDE diagnostics and fixed to the 3-tuple annotation.
