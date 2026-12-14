"""Seed PostgreSQL with policy rules, 50k claims_history rows, and dev claims.

Usage:
    python scripts/seed_db.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import get_settings
from src.extractor import regex_fallback_extract
from src.schemas import ClaimForm

RULE_LINE_RE = re.compile(r"^- \*\*Rule\s+([0-9]+\.[0-9]+)\*\*:\s*(.+)$")
SECTION_RE = re.compile(r"^##\s+\d+\.\s+(.+)$")


def load_policy_rules(cur, policy_path: Path) -> int:
    """Parse numbered policy rules from policy.md and upsert into policy_rules."""
    section = "General"
    rows: list[tuple[str, str, str]] = []
    for line in policy_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        sec_match = SECTION_RE.match(line)
        if sec_match:
            section = sec_match.group(1).strip()
            continue
        rule_match = RULE_LINE_RE.match(line)
        if rule_match:
            rows.append((rule_match.group(1), section, rule_match.group(2).strip()))

    if rows:
        execute_values(
            cur,
            """
            INSERT INTO policy_rules (rule_id, category, rule_text)
            VALUES %s
            ON CONFLICT (rule_id) DO UPDATE SET
                category = EXCLUDED.category,
                rule_text = EXCLUDED.rule_text;
            """,
            rows,
        )
    return len(rows)


def load_claims_history(cur, csv_path: Path) -> int:
    """Load 50,000 synthetic history rows into claims_history using parameterized batches."""
    cur.execute("SELECT COUNT(*) FROM claims_history;")
    existing = cur.fetchone()[0]
    if existing >= 50_000:
        return existing

    cur.execute("TRUNCATE TABLE claims_history RESTART IDENTITY;")
    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        batch = [
            (
                r["employee_id"],
                r["bill_date"],
                r["vendor"],
                r["bill_number"],
                r["amount"],
                r["category"],
            )
            for r in reader
        ]

    execute_values(
        cur,
        """
        INSERT INTO claims_history (employee_id, bill_date, vendor, bill_number, amount, category)
        VALUES %s;
        """,
        batch,
        page_size=2000,
    )
    return len(batch)


def load_dev_claims(cur, dev_path: Path) -> int:
    """Seed valid dev claims into claims and bills tables using parameterized queries."""
    inserted = 0
    for line in dev_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        form = ClaimForm(**item["claim_form"])
        bill = regex_fallback_extract(item["bill_text"])
        if not (bill.vendor and bill.bill_number and bill.bill_date and bill.amount and bill.category):
            continue

        cur.execute(
            """
            INSERT INTO claims (
                employee_id, employee_grade, trip_purpose,
                travel_start, travel_end, manager_approval, is_airport_trip
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING claim_id;
            """,
            (
                form.employee_id,
                form.employee_grade,
                form.trip_purpose,
                form.travel_start,
                form.travel_end,
                form.manager_approval,
                form.is_airport_trip,
            ),
        )
        claim_id = cur.fetchone()[0]

        cur.execute(
            """
            INSERT INTO bills (
                claim_id, vendor, bill_number, bill_date,
                amount, category, gst_number, bill_time, raw_extracted
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_bills_dedup DO NOTHING;
            """,
            (
                claim_id,
                bill.vendor,
                bill.bill_number,
                bill.bill_date,
                bill.amount,
                bill.category,
                bill.gst_number,
                bill.bill_time,
                json.dumps(bill.model_dump(mode="json")),
            ),
        )
        inserted += 1
    return inserted


def main() -> None:
    settings = get_settings()
    schema_sql = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")

    with psycopg2.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(schema_sql)
            n_rules = load_policy_rules(cur, ROOT / "data" / "policy.md")
            n_hist = load_claims_history(cur, ROOT / "data" / "claims_history.csv")
            n_dev = load_dev_claims(cur, ROOT / "data" / "dev_claims.jsonl")

    print(
        f"Seeded PostgreSQL: {n_rules} policy_rules, "
        f"{n_hist} claims_history rows, {n_dev} dev claims processed."
    )


if __name__ == "__main__":
    main()
