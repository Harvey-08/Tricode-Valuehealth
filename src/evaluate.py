"""Evaluation harness comparing a simple keyword baseline vs. ClaimDecider.

Usage:
    python -m src.evaluate
    python -m src.evaluate --use-postgres
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from src.config import Settings
from src.decider import ClaimDecider, InMemoryRulesBackend
from src.extractor import BillExtractor, regex_fallback_extract
from src.retriever import HybridPolicyRetriever
from src.schemas import ClaimForm

ROOT = Path(__file__).resolve().parents[1]
DEV_PATH = ROOT / "data" / "dev_claims.jsonl"
TEST_PATH = ROOT / "data" / "sealed_test.jsonl"
PREDICTIONS_PATH = ROOT / "predictions.csv"

_GST_RE = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")


def baseline_predict(bill_text: str) -> tuple[str, str]:
    """Simple keyword/regex baseline without SQL state, date checks, or RAG."""
    bill = regex_fallback_extract(bill_text)
    if not _GST_RE.search(bill_text.upper()) or bill.amount is None or bill.bill_date is None:
        return "needs_more_info", "5.1"
    if bill.category == "meal" and bill.amount > 800:
        return "reject", "1.1"
    if bill.category == "hotel" and bill.amount > 4000:
        return "reject", "3.2"
    rule_map = {"meal": "1.1", "cab": "2.1", "hotel": "3.1", "train": "4.1"}
    return "approve", rule_map.get(bill.category or "", "5.1")


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _build_decider(use_postgres: bool = False) -> ClaimDecider:
    settings = Settings(enable_semantic_embeddings=False)
    if use_postgres:
        import psycopg2
        from src.rules_sql import PostgresRulesBackend

        with psycopg2.connect(settings.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute("TRUNCATE claims RESTART IDENTITY CASCADE;")
        backend = PostgresRulesBackend(database_url=settings.database_url)
    else:
        backend = InMemoryRulesBackend()

    return ClaimDecider(
        extractor=BillExtractor(settings=settings),
        retriever=HybridPolicyRetriever(
            policy_path=settings.policy_path,
            enable_semantic=False,
        ),
        backend=backend,
        settings=settings,
    )


def evaluate_dataset(
    rows: list[dict[str, Any]], decider: ClaimDecider
) -> tuple[dict[str, float], list[dict[str, Any]], list[dict[str, str]]]:
    """Evaluate baseline and ClaimDecider on a labelled dataset."""
    base_dec_ok = 0
    base_rule_ok = 0
    sys_dec_ok = 0
    sys_rule_ok = 0
    errors: list[dict[str, Any]] = []
    predictions: list[dict[str, Any]] = []

    for row in rows:
        form = ClaimForm(**row["claim_form"])
        bill_text = row["bill_text"]
        exp_dec = row["expected_decision"]
        exp_rule = row["expected_rule_id"]

        b_dec, b_rule = baseline_predict(bill_text)
        if b_dec == exp_dec:
            base_dec_ok += 1
        if b_rule == exp_rule:
            base_rule_ok += 1

        res = decider.evaluate(claim_form=form, bill_text=bill_text)
        p_dec = res.decision.decision
        p_rule = res.decision.rule_id

        if p_dec == exp_dec:
            sys_dec_ok += 1
        if p_rule == exp_rule:
            sys_rule_ok += 1

        if p_dec != exp_dec or p_rule != exp_rule:
            errors.append(
                {
                    "claim_uid": row["claim_uid"],
                    "scenario": row.get("scenario", "unknown"),
                    "expected": f"{exp_dec} ({exp_rule})",
                    "predicted": f"{p_dec} ({p_rule})",
                    "reason": res.decision.reason,
                }
            )

        predictions.append(
            {
                "claim_uid": row["claim_uid"],
                "decision": p_dec,
                "rule_id": p_rule,
                "reason": res.decision.reason,
            }
        )

    n = max(len(rows), 1)
    metrics = {
        "n": len(rows),
        "baseline_decision_acc": base_dec_ok / n,
        "baseline_rule_acc": base_rule_ok / n,
        "system_decision_acc": sys_dec_ok / n,
        "system_rule_acc": sys_rule_ok / n,
    }
    return metrics, errors, predictions


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate baseline vs ClaimDecider.")
    parser.add_argument("--use-postgres", action="store_true", help="Use PostgresRulesBackend.")
    args = parser.parse_args()

    dev_rows = _load_jsonl(DEV_PATH)
    dev_decider = _build_decider(use_postgres=args.use_postgres)
    dev_metrics, dev_errors, _ = evaluate_dataset(dev_rows, dev_decider)

    print("=== DEV SET EVALUATION (data/dev_claims.jsonl) ===")
    print(f"Samples: {dev_metrics['n']}")
    print(
        f"Baseline  -> Decision Acc: {dev_metrics['baseline_decision_acc']:.2%}, "
        f"Rule Acc: {dev_metrics['baseline_rule_acc']:.2%}"
    )
    print(
        f"ClaimDecider -> Decision Acc: {dev_metrics['system_decision_acc']:.2%}, "
        f"Rule Acc: {dev_metrics['system_rule_acc']:.2%}"
    )
    if dev_errors:
        print("\nDev Error Analysis:")
        by_scenario = Counter(e["scenario"] for e in dev_errors)
        print("Errors by scenario:", dict(by_scenario))
        for err in dev_errors[:10]:
            print(f"  - {err['claim_uid']} [{err['scenario']}]: expected {err['expected']}, got {err['predicted']}")
    else:
        print("\nDev Error Analysis: 0 errors on dev set.")

    # Run once on sealed test set and write predictions.csv
    test_rows = _load_jsonl(TEST_PATH)
    test_decider = _build_decider(use_postgres=args.use_postgres)
    test_metrics, test_errors, test_preds = evaluate_dataset(test_rows, test_decider)

    with PREDICTIONS_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["claim_uid", "decision", "rule_id", "reason"])
        writer.writeheader()
        writer.writerows(test_preds)

    print("\n=== SEALED TEST EVALUATION (data/sealed_test.jsonl) ===")
    print(f"Samples: {test_metrics['n']}")
    print(
        f"Baseline  -> Decision Acc: {test_metrics['baseline_decision_acc']:.2%}, "
        f"Rule Acc: {test_metrics['baseline_rule_acc']:.2%}"
    )
    print(
        f"ClaimDecider -> Decision Acc: {test_metrics['system_decision_acc']:.2%}, "
        f"Rule Acc: {test_metrics['system_rule_acc']:.2%}"
    )
    print(f"Wrote {len(test_preds)} predictions to {PREDICTIONS_PATH}")


if __name__ == "__main__":
    main()
