"""Run EXPLAIN ANALYZE BEFORE and AFTER applying sql/indexes.sql on claims_history.

Usage:
    python scripts/benchmark_queries.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import get_settings

QUERY_EMP_DATE = """
EXPLAIN ANALYZE
SELECT id, employee_id, bill_date, vendor, amount, category
FROM claims_history
WHERE employee_id = %s
  AND bill_date BETWEEN %s AND %s;
"""

QUERY_DEDUP = """
EXPLAIN ANALYZE
SELECT id
FROM claims_history
WHERE vendor = %s
  AND bill_number = %s
  AND bill_date = %s
  AND amount = %s;
"""


def _run_explain(cur, sql: str, params: tuple) -> str:
    cur.execute(sql, params)
    return "\n".join(row[0] for row in cur.fetchall())


def main() -> None:
    settings = get_settings()
    indexes_sql = (ROOT / "sql" / "indexes.sql").read_text(encoding="utf-8")

    with psycopg2.connect(settings.database_url) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM claims_history;")
            total = cur.fetchone()[0]
            if total == 0:
                raise RuntimeError("claims_history is empty. Run `python scripts/seed_db.py` first.")

            # Fetch a real sample row for realistic parameters
            cur.execute(
                "SELECT employee_id, bill_date, vendor, bill_number, amount FROM claims_history LIMIT 1;"
            )
            emp_id, b_date, vendor, bill_no, amount = cur.fetchone()

            # Drop benchmark indexes to measure BEFORE state
            cur.execute("DROP INDEX IF EXISTS idx_claims_history_emp_date;")
            cur.execute("DROP INDEX IF EXISTS idx_claims_history_dedup;")
            cur.execute("ANALYZE claims_history;")

            print(f"=== BENCHMARK ON claims_history ({total} rows) ===")
            print("\n--- BEFORE INDEXES: (a) employee_id + bill_date range ---")
            print(_run_explain(cur, QUERY_EMP_DATE, (emp_id, "2024-01-01", "2024-06-30")))

            print("\n--- BEFORE INDEXES: (b) duplicate check ---")
            print(_run_explain(cur, QUERY_DEDUP, (vendor, bill_no, b_date, amount)))

            # Apply sql/indexes.sql and ANALYZE
            cur.execute(indexes_sql)
            cur.execute("ANALYZE claims_history;")

            print("\n--- AFTER INDEXES: (a) employee_id + bill_date range ---")
            print(_run_explain(cur, QUERY_EMP_DATE, (emp_id, "2024-01-01", "2024-06-30")))

            print("\n--- AFTER INDEXES: (b) duplicate check ---")
            print(_run_explain(cur, QUERY_DEDUP, (vendor, bill_no, b_date, amount)))


if __name__ == "__main__":
    main()
