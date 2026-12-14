# Runbook

## Setup & Run
1. Install pinned dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and optionally set `GROQ_API_KEY`. Default `DATABASE_URL` points to Docker PostgreSQL on port `5433`.
3. Start PostgreSQL, generate synthetic data, and seed the 50,000-row history table:
   ```bash
   docker compose up -d
   python scripts/generate_data.py
   python scripts/seed_db.py
   ```
4. Run `EXPLAIN ANALYZE` benchmarks and evaluation:
   ```bash
   python scripts/benchmark_queries.py
   python -m src.evaluate --use-postgres
   ```
5. Start the API:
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
- **Port 5432 conflict on Windows**: `docker-compose.yml` maps PostgreSQL to host port `5433` (`localhost:5433`) to avoid colliding with any local Windows PostgreSQL service on `5432`.
- **Semantic embeddings offline**: Set `ENABLE_SEMANTIC_EMBEDDINGS=false` in `.env` to run BM25-only retrieval without downloading HuggingFace weights.
