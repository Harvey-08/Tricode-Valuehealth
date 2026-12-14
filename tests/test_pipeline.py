"""Unit and API smoke tests for the Expense Claim Checker pipeline."""

import os
import unittest
from datetime import date

from fastapi.testclient import TestClient

from src.api.main import app, get_decider
from src.config import Settings, get_settings
from src.decider import CitationValidator, ClaimDecider, InMemoryRulesBackend
from src.extractor import BillExtractor
from src.retriever import HybridPolicyRetriever, reciprocal_rank_fusion
from src.schemas import ClaimForm, DecisionOutput, PolicyRule


def _make_decider() -> ClaimDecider:
    settings = Settings(groq_api_key="", enable_semantic_embeddings=False, policy_path="data/policy.md")
    return ClaimDecider(
        extractor=BillExtractor(settings=settings),
        retriever=HybridPolicyRetriever(policy_path="data/policy.md", enable_semantic=False),
        backend=InMemoryRulesBackend(),
        settings=settings,
    )


def _sample_form(**overrides) -> ClaimForm:
    data = {
        "employee_id": "E104",
        "employee_grade": "L2",
        "trip_purpose": "Client workshop",
        "travel_start": date(2026, 10, 10),
        "travel_end": date(2026, 10, 15),
        "manager_approval": False,
        "is_airport_trip": False,
    }
    data.update(overrides)
    return ClaimForm(**data)


class TestExpenseClaimPipeline(unittest.TestCase):
    """Core pipeline and FastAPI smoke tests (compatible with pytest and unittest)."""

    def test_missing_gst_routes_to_needs_more_info(self) -> None:
        decider = _make_decider()
        res = decider.evaluate(
            claim_form=_sample_form(),
            bill_text="Spice Garden Restaurant\nBill #SG-101\nDate: 2026-10-12\nTotal: ₹450",
        )
        self.assertEqual(res.decision.decision, "needs_more_info")
        self.assertEqual(res.decision.rule_id, "5.1")
        self.assertIn("gst_number", res.decision.missing_fields)

    def test_daily_meal_cap_rejects_second_bill(self) -> None:
        decider = _make_decider()
        form = _sample_form()

        first = decider.evaluate(
            claim_form=form,
            bill_text=(
                "Spice Garden Restaurant\nBill #SG-401\nDate: 2026-10-12\n"
                "Total: ₹550\nGSTIN: 29ABCDE1234F1Z5"
            ),
        )
        self.assertEqual(first.decision.decision, "approve")
        self.assertEqual(first.decision.rule_id, "1.1")

        second = decider.evaluate(
            claim_form=form,
            bill_text=(
                "Cafe Brew Restaurant\nBill #CB-88\nDate: 2026-10-12\n"
                "Total: ₹400\nGSTIN: 29XYZPQ9876A1Z2"
            ),
        )
        self.assertEqual(second.decision.decision, "reject")
        self.assertEqual(second.decision.rule_id, "1.1")

    def test_duplicate_bill_is_rejected(self) -> None:
        decider = _make_decider()
        form = _sample_form()
        bill = (
            "Spice Garden Restaurant\nBill #SG-500\nDate: 2026-10-12\n"
            "Total: ₹300\nGSTIN: 29ABCDE1234F1Z5"
        )
        first = decider.evaluate(claim_form=form, bill_text=bill)
        self.assertEqual(first.decision.decision, "approve")

        dup = decider.evaluate(claim_form=form, bill_text=bill)
        self.assertEqual(dup.decision.decision, "reject")
        self.assertEqual(dup.decision.rule_id, "5.2")

    def test_hotel_over_limit_requires_manager_approval(self) -> None:
        decider = _make_decider()
        bill = (
            "Grand Residency Hotel\nInvoice #HR-99\nDate: 2026-10-12\n"
            "Total: ₹5200\nGSTIN: 29ABCDE1234F1Z5"
        )
        denied = decider.evaluate(claim_form=_sample_form(manager_approval=False), bill_text=bill)
        self.assertEqual(denied.decision.decision, "reject")
        self.assertEqual(denied.decision.rule_id, "3.2")

    def test_cab_after_9pm_is_approved(self) -> None:
        decider = _make_decider()
        bill = (
            "City Cab Services\nReceipt #CB-77\nDate: 2026-10-12 22:15\n"
            "Fare: ₹620\nGSTIN: 29ABCDE1234F1Z5"
        )
        res = decider.evaluate(claim_form=_sample_form(), bill_text=bill)
        self.assertEqual(res.decision.decision, "approve")
        self.assertEqual(res.decision.rule_id, "2.1")

    def test_rrf_and_citation_validator(self) -> None:
        fused = reciprocal_rank_fusion([["1.1", "2.1"], ["2.1", "5.1"]])
        self.assertEqual(fused[0], "2.1")

        rules = [PolicyRule(rule_id="1.1", category="Meals", text="Cap is 800")]
        valid = DecisionOutput(decision="approve", rule_id="1.1", reason="Within cap.")
        invalid = DecisionOutput(decision="approve", rule_id="9.9", reason="Made up rule.")
        self.assertTrue(CitationValidator.is_valid(valid, rules))
        self.assertFalse(CitationValidator.is_valid(invalid, rules))

    def test_api_smoke_endpoints(self) -> None:
        os.environ["ENABLE_SEMANTIC_EMBEDDINGS"] = "false"
        os.environ["GROQ_API_KEY"] = ""
        get_settings.cache_clear()
        get_decider.cache_clear()
        client = TestClient(app)

        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        version = client.get("/version")
        self.assertEqual(version.status_code, 200)
        self.assertIn("commit_sha", version.json())
        self.assertIn("model_version", version.json())

        rules = client.get("/policy/rules")
        self.assertEqual(rules.status_code, 200)
        self.assertGreaterEqual(len(rules.json()), 5)

        eval_res = client.post(
            "/claims/evaluate",
            json={
                "claim_form": {
                    "employee_id": "E200",
                    "employee_grade": "L3",
                    "trip_purpose": "Airport transfer",
                    "travel_start": "2026-10-10",
                    "travel_end": "2026-10-15",
                    "manager_approval": False,
                    "is_airport_trip": True,
                },
                "bill_text": (
                    "Airport Cab Co\nBill #AC-12\nDate: 2026-10-12 14:30\n"
                    "Total: ₹780\nGSTIN: 29ABCDE1234F1Z5"
                ),
            },
        )
        self.assertEqual(eval_res.status_code, 200)
        body = eval_res.json()
        self.assertEqual(body["decision"]["decision"], "approve")
        self.assertEqual(body["decision"]["rule_id"], "2.1")
