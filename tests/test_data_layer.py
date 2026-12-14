"""Unit tests for Person 1's data layer: PostgresRulesBackend, data split, and evaluation."""

import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from psycopg2 import errors

from scripts.generate_data import generate_synthetic_claims, split_groups
from src.evaluate import baseline_predict
from src.rules_sql import PostgresRulesBackend
from src.schemas import ClaimForm, DecisionOutput, ExtractedBill


def _sample_form() -> ClaimForm:
    return ClaimForm(
        employee_id="E104",
        employee_grade="L2",
        trip_purpose="Client workshop",
        travel_start=date(2026, 10, 10),
        travel_end=date(2026, 10, 15),
    )


def _sample_bill() -> ExtractedBill:
    return ExtractedBill(
        vendor="Spice Garden Restaurant",
        bill_number="SG-101",
        bill_date=date(2026, 10, 12),
        amount=450.0,
        category="meal",
        gst_number="29ABCDE1234F1Z5",
        raw_text="Spice Garden Restaurant\nTotal: 450",
    )


class TestDataLayer(unittest.TestCase):
    """Tests for PostgresRulesBackend (mocked psycopg2), data split, and baseline."""

    def test_split_has_at_least_30_sealed_test_and_no_group_leakage(self) -> None:
        groups = generate_synthetic_claims(seed=42)
        dev, test = split_groups(groups, seed=42, min_test_claims=35)
        self.assertGreaterEqual(len(test), 30)
        self.assertGreater(len(dev), 0)
        dev_ids = {c["claim_uid"] for c in dev}
        test_ids = {c["claim_uid"] for c in test}
        self.assertTrue(dev_ids.isdisjoint(test_ids))

    def test_baseline_predict_catches_missing_gst(self) -> None:
        dec, rule = baseline_predict("Spice Garden Restaurant\nDate: 2026-10-12\nTotal: ₹450")
        self.assertEqual(dec, "needs_more_info")
        self.assertEqual(rule, "5.1")

    @patch("src.rules_sql.psycopg2.connect")
    def test_postgres_backend_unique_violation_returns_duplicate(self, mock_connect: MagicMock) -> None:
        conn = MagicMock()
        cur = MagicMock()
        cur.fetchone.return_value = (1,)
        cur.execute.side_effect = [None, errors.UniqueViolation("duplicate")]
        conn.cursor.return_value.__enter__.return_value = cur
        mock_connect.return_value = conn

        backend = PostgresRulesBackend("postgresql://postgres:postgres@localhost:5432/expense_claims")
        is_dup, claim_id, bill_id = backend.check_duplicate_and_insert(_sample_form(), _sample_bill())

        self.assertTrue(is_dup)
        self.assertIsNone(claim_id)
        self.assertIsNone(bill_id)
        conn.rollback.assert_called_once()

    @patch("src.rules_sql.psycopg2.connect")
    def test_postgres_backend_daily_meal_total_uses_window_sql(self, mock_connect: MagicMock) -> None:
        conn = MagicMock()
        cur = MagicMock()
        cur.fetchone.return_value = (950.0,)
        conn.cursor.return_value.__enter__.return_value = cur
        mock_connect.return_value = conn

        backend = PostgresRulesBackend("postgresql://postgres:postgres@localhost:5432/expense_claims")
        total = backend.get_daily_meal_total("E104", date(2026, 10, 12))

        self.assertEqual(total, 950.0)
        executed_sql = cur.execute.call_args[0][0]
        self.assertIn("OVER (PARTITION BY", executed_sql)

    @patch("src.rules_sql.psycopg2.connect")
    def test_postgres_backend_save_decision_and_audit_single_tx(self, mock_connect: MagicMock) -> None:
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        mock_connect.return_value = conn

        backend = PostgresRulesBackend("postgresql://postgres:postgres@localhost:5432/expense_claims")
        decision = DecisionOutput(decision="approve", rule_id="1.1", reason="Within cap.")
        backend.save_decision_and_audit(10, decision, {"stage": "rag_decision"})

        self.assertEqual(cur.execute.call_count, 2)
        conn.__enter__.assert_called_once()
        conn.__exit__.assert_called_once()
