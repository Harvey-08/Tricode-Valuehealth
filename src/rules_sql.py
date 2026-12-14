"""PostgreSQL implementation of the RulesBackend protocol for Track A."""

from __future__ import annotations

import logging
from typing import Any, Optional

import psycopg2
from psycopg2 import errors
from psycopg2.extras import Json

from src.config import get_settings
from src.schemas import ClaimForm, DecisionOutput, ExtractedBill

logger = logging.getLogger(__name__)


class PostgresRulesBackend:
    """PostgreSQL-backed RulesBackend using parameterized psycopg2 queries."""

    def __init__(self, database_url: Optional[str] = None) -> None:
        self.database_url = database_url or get_settings().database_url

    def _connect(self):
        return psycopg2.connect(self.database_url)

    def ping(self) -> bool:
        """Check PostgreSQL connectivity."""
        try:
            with psycopg2.connect(self.database_url, connect_timeout=2) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1;")
                    cur.fetchone()
            return True
        except Exception as exc:
            logger.warning("Postgres ping failed: %s", exc)
            return False

    def check_duplicate_and_insert(
        self, claim_form: ClaimForm, bill: ExtractedBill
    ) -> tuple[bool, Optional[int], Optional[int]]:
        """Insert claim and bill; return (is_duplicate, claim_id, bill_id)."""
        conn = self._connect()
        try:
            with conn:
                with conn.cursor() as cur:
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
                            claim_form.employee_id,
                            claim_form.employee_grade,
                            claim_form.trip_purpose,
                            claim_form.travel_start,
                            claim_form.travel_end,
                            claim_form.manager_approval,
                            claim_form.is_airport_trip,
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
                        RETURNING bill_id;
                        """,
                        (
                            claim_id,
                            bill.vendor,
                            bill.bill_number or "UNKNOWN",
                            bill.bill_date,
                            bill.amount,
                            bill.category,
                            bill.gst_number,
                            bill.bill_time,
                            Json(bill.model_dump(mode="json")),
                        ),
                    )
                    bill_id = cur.fetchone()[0]
                    return False, claim_id, bill_id
        except errors.UniqueViolation:
            conn.rollback()
            return True, None, None
        finally:
            conn.close()

    def get_daily_meal_total(self, employee_id: str, bill_date: Any) -> float:
        """Compute cumulative meal spend for employee_id on bill_date via SQL window function."""
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT
                        SUM(b.amount) OVER (PARTITION BY c.employee_id, b.bill_date) AS daily_total
                    FROM bills b
                    JOIN claims c ON c.claim_id = b.claim_id
                    WHERE c.employee_id = %s
                      AND b.bill_date = %s
                      AND b.category = 'meal';
                    """,
                    (employee_id, bill_date),
                )
                row = cur.fetchone()
                return float(row[0]) if row and row[0] is not None else 0.0
        finally:
            conn.close()

    def save_decision_and_audit(
        self, bill_id: Optional[int], decision: DecisionOutput, audit_details: dict[str, Any]
    ) -> None:
        """Persist decision and audit_logs record inside a single ACID transaction."""
        conn = self._connect()
        try:
            with conn:
                with conn.cursor() as cur:
                    if bill_id is not None:
                        cur.execute(
                            """
                            INSERT INTO decisions (bill_id, decision, rule_id, reason)
                            VALUES (%s, %s, %s, %s)
                            ON CONFLICT (bill_id) DO UPDATE SET
                                decision = EXCLUDED.decision,
                                rule_id = EXCLUDED.rule_id,
                                reason = EXCLUDED.reason,
                                decided_at = NOW();
                            """,
                            (bill_id, decision.decision, decision.rule_id, decision.reason),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO decisions (bill_id, decision, rule_id, reason)
                            VALUES (NULL, %s, %s, %s);
                            """,
                            (decision.decision, decision.rule_id, decision.reason),
                        )

                    cur.execute(
                        """
                        INSERT INTO audit_logs (bill_id, step_name, details)
                        VALUES (%s, %s, %s);
                        """,
                        (
                            bill_id,
                            str(audit_details.get("stage", "decision")),
                            Json(audit_details),
                        ),
                    )
        finally:
            conn.close()
