# Runbook

## Setup & Run
1. Copy `.env.example` to `.env` and set `GROQ_API_KEY` (and `DATABASE_URL` once Postgres is running).
2. Start the API:
   ```bash
   uvicorn src.api.main:app --host 0.0.0.0 --port 8000
   ```

## Test
Run the automated unit and API smoke tests:
```bash
python -m unittest discover -s tests -v
```

## Troubleshooting
- **Groq API rate limit / missing key**: `BillExtractor` and `ClaimDecider` automatically fall back to deterministic regex extraction and rule evaluation so local tests and smoke checks still run.
- **Semantic embeddings offline**: Set `ENABLE_SEMANTIC_EMBEDDINGS=false` in `.env` to run BM25-only retrieval without downloading HuggingFace weights.
