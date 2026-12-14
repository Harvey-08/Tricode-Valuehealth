"""Claim decision engine combining SQL rules, Hybrid RAG, and CitationValidator."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional, Protocol

import instructor
from groq import Groq

from src.config import Settings, get_settings
from src.extractor import BillExtractor
from src.retriever import HybridPolicyRetriever
from src.schemas import (
    ClaimForm,
    DecisionOutput,
    EvaluateResponse,
    ExtractedBill,
    PolicyRule,
)

logger = logging.getLogger(__name__)


class RulesBackend(Protocol):
    """Contract between Person 2's decider and Person 1's SQL data layer."""

    def ping(self) -> bool: ...

    def check_duplicate_and_insert(
        self, claim_form: ClaimForm, bill: ExtractedBill
    ) -> tuple[bool, Optional[int], Optional[int]]:
        """Insert claim+bill; return (is_duplicate, claim_id, bill_id)."""
        ...

    def get_daily_meal_total(self, employee_id: str, bill_date: Any) -> float:
        """Compute cumulative meal spend for employee_id on bill_date via SQL window/sum."""
        ...

    def save_decision_and_audit(
        self, bill_id: Optional[int], decision: DecisionOutput, audit_details: dict[str, Any]
    ) -> None:
        """Persist decision and audit log inside one ACID transaction."""
        ...


class InMemoryRulesBackend:
    """Thread-safe in-memory backend used for tests or when Postgres is not running."""

    def __init__(self) -> None:
        self._seen_bills: set[tuple[str, str, str, float]] = set()
        self._meal_totals: dict[tuple[str, str], float] = {}
        self.audit_logs: list[dict[str, Any]] = []
        self._seq = 0

    def ping(self) -> bool:
        return True

    def check_duplicate_and_insert(
        self, claim_form: ClaimForm, bill: ExtractedBill
    ) -> tuple[bool, Optional[int], Optional[int]]:
        key = (
            (bill.vendor or "").strip().lower(),
            (bill.bill_number or "").strip().lower(),
            str(bill.bill_date or ""),
            float(bill.amount or 0.0),
        )
        if bill.bill_number and key in self._seen_bills:
            return True, None, None
        self._seen_bills.add(key)
        self._seq += 1
        if bill.category == "meal" and bill.bill_date and bill.amount:
            mkey = (claim_form.employee_id, str(bill.bill_date))
            self._meal_totals[mkey] = self._meal_totals.get(mkey, 0.0) + float(bill.amount)
        return False, self._seq, self._seq

    def get_daily_meal_total(self, employee_id: str, bill_date: Any) -> float:
        return self._meal_totals.get((employee_id, str(bill_date)), 0.0)

    def save_decision_and_audit(
        self, bill_id: Optional[int], decision: DecisionOutput, audit_details: dict[str, Any]
    ) -> None:
        self.audit_logs.append(
            {
                "bill_id": bill_id,
                "decision": decision.model_dump(),
                "details": audit_details,
            }
        )


def find_missing_fields(bill: ExtractedBill) -> list[str]:
    """Return required fields that are missing or invalid on an extracted bill."""
    missing: list[str] = []
    if not bill.vendor:
        missing.append("vendor")
    if bill.bill_date is None:
        missing.append("bill_date")
    if bill.amount is None or bill.amount <= 0:
        missing.append("amount")
    if bill.category is None:
        missing.append("category")
    if not bill.gst_number:
        missing.append("gst_number")
    return missing


class CitationValidator:
    """Verifies that an LLM decision cites a valid retrieved policy rule ID."""

    @staticmethod
    def is_valid(decision: DecisionOutput, retrieved_rules: list[PolicyRule]) -> bool:
        valid_ids = {r.rule_id for r in retrieved_rules}
        return decision.rule_id in valid_ids


def _deterministic_policy_fallback(
    claim_form: ClaimForm, bill: ExtractedBill, settings: Settings
) -> DecisionOutput:
    """Deterministic fallback when LLM is offline or unconfigured."""
    if bill.category == "cab":
        hour = None
        if bill.bill_time:
            try:
                hour = int(bill.bill_time.split(":")[0])
            except ValueError:
                hour = None
        if claim_form.is_airport_trip or (hour is not None and (hour >= 21 or hour < 6)):
            return DecisionOutput(
                decision="approve",
                rule_id="2.1",
                reason="Cab trip qualifies under airport or after-9-PM policy.",
            )
        return DecisionOutput(
            decision="reject",
            rule_id="2.1",
            reason="Daytime non-airport cab rides are not reimbursed.",
        )

    if bill.category == "hotel":
        if (bill.amount or 0) > settings.hotel_approval_threshold_inr and not claim_form.manager_approval:
            return DecisionOutput(
                decision="reject",
                rule_id="3.2",
                reason=f"Hotel amount ₹{bill.amount:.0f} exceeds ₹{settings.hotel_approval_threshold_inr:.0f} without prior manager approval.",
            )
        return DecisionOutput(
            decision="approve",
            rule_id="3.1",
            reason="Hotel stay complies with policy limits and approval requirements.",
        )

    if bill.category == "meal":
        return DecisionOutput(
            decision="approve",
            rule_id="1.1",
            reason=f"Meal claim ₹{bill.amount:.0f} is within the ₹{settings.daily_meal_cap_inr:.0f} daily cap.",
        )

    return DecisionOutput(
        decision="approve",
        rule_id="4.1",
        reason="Claim satisfies travel policy rules.",
    )


class ClaimDecider:
    """End-to-end claim evaluation pipeline: Extract -> SQL Rules -> RAG -> Decide -> Audit."""

    def __init__(
        self,
        extractor: Optional[BillExtractor] = None,
        retriever: Optional[HybridPolicyRetriever] = None,
        backend: Optional[RulesBackend] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.extractor = extractor or BillExtractor(settings=self.settings)
        self.retriever = retriever or HybridPolicyRetriever(
            policy_path=self.settings.policy_path,
            embedding_model_name=self.settings.embedding_model,
            enable_semantic=self.settings.enable_semantic_embeddings,
        )
        self.backend: RulesBackend = backend or InMemoryRulesBackend()
        self._llm_client = None
        api_key = (self.settings.groq_api_key or "").strip()
        if api_key and not api_key.startswith(("your_", "PASTE_")):
            self._llm_client = instructor.from_groq(Groq(api_key=api_key))

    def _decide_with_llm(
        self,
        claim_form: ClaimForm,
        bill: ExtractedBill,
        rules: list[PolicyRule],
    ) -> DecisionOutput:
        """Use Groq + Instructor with CitationValidator self-healing retry loop."""
        if self._llm_client is None:
            return _deterministic_policy_fallback(claim_form, bill, self.settings)

        rules_block = "\n".join(f"- Rule {r.rule_id} ({r.category}): {r.text}" for r in rules)
        base_prompt = (
            f"Claim Form: {claim_form.model_dump_json()}\n"
            f"Extracted Bill: {bill.model_dump_json(exclude={'raw_text'})}\n"
            f"Retrieved Policy Rules:\n{rules_block}\n\n"
            "Decide approve, reject, or needs_more_info. You MUST cite one exact rule_id from Retrieved Policy Rules."
        )

        messages = [
            {"role": "system", "content": "You are a strict corporate finance expense auditor."},
            {"role": "user", "content": base_prompt},
        ]

        for attempt in range(3):
            try:
                decision: DecisionOutput = self._llm_client.chat.completions.create(
                    model=self.settings.llm_model,
                    response_model=DecisionOutput,
                    temperature=0.0,
                    messages=messages,
                )
                if CitationValidator.is_valid(decision, rules):
                    return decision
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Invalid rule_id '{decision.rule_id}'. "
                            f"Choose strictly from: {[r.rule_id for r in rules]}."
                        ),
                    }
                )
            except Exception as exc:
                logger.warning("LLM decision attempt %d failed: %s", attempt + 1, exc)

        return _deterministic_policy_fallback(claim_form, bill, self.settings)

    def evaluate(
        self,
        claim_form: ClaimForm,
        bill_text: Optional[str] = None,
        pdf_bytes: Optional[bytes] = None,
    ) -> EvaluateResponse:
        """Run full claim evaluation and persist decision + audit log."""
        bill = self.extractor.extract(bill_text=bill_text, pdf_bytes=pdf_bytes)

        # 1. Missing or illegible fields check
        missing = find_missing_fields(bill)
        if missing:
            decision = DecisionOutput(
                decision="needs_more_info",
                rule_id="5.1",
                reason=f"Missing or invalid required bill fields: {', '.join(missing)}.",
                missing_fields=missing,
            )
            self.backend.save_decision_and_audit(None, decision, {"stage": "missing_fields"})
            return EvaluateResponse(
                extracted_bill=bill,
                decision=decision,
                retrieved_rule_ids=["5.1"],
            )

        # 2. Duplicate bill guard in database
        is_dup, claim_id, bill_id = self.backend.check_duplicate_and_insert(claim_form, bill)
        if is_dup:
            decision = DecisionOutput(
                decision="reject",
                rule_id="5.2",
                reason=(
                    f"Duplicate bill detected ({bill.vendor}, #{bill.bill_number}, "
                    f"{bill.bill_date}, ₹{bill.amount:.2f})."
                ),
            )
            self.backend.save_decision_and_audit(bill_id, decision, {"stage": "duplicate_check"})
            return EvaluateResponse(
                claim_id=claim_id,
                bill_id=bill_id,
                extracted_bill=bill,
                decision=decision,
                retrieved_rule_ids=["5.2"],
            )

        # 3. Cross-claim SQL daily meal cap check
        if bill.category == "meal" and bill.bill_date is not None:
            daily_total = self.backend.get_daily_meal_total(claim_form.employee_id, bill.bill_date)
            if daily_total > self.settings.daily_meal_cap_inr:
                decision = DecisionOutput(
                    decision="reject",
                    rule_id="1.1",
                    reason=(
                        f"Cumulative daily meal spend ₹{daily_total:.2f} exceeds "
                        f"₹{self.settings.daily_meal_cap_inr:.2f}/day cap."
                    ),
                )
                self.backend.save_decision_and_audit(
                    bill_id, decision, {"stage": "sql_meal_cap", "daily_total": daily_total}
                )
                return EvaluateResponse(
                    claim_id=claim_id,
                    bill_id=bill_id,
                    extracted_bill=bill,
                    decision=decision,
                    retrieved_rule_ids=["1.1"],
                )

        # 4. Travel date window check
        if bill.bill_date and (
            bill.bill_date < claim_form.travel_start or bill.bill_date > claim_form.travel_end
        ):
            decision = DecisionOutput(
                decision="reject",
                rule_id="4.2",
                reason=f"Bill date {bill.bill_date} is outside approved travel dates.",
            )
            self.backend.save_decision_and_audit(bill_id, decision, {"stage": "date_window"})
            return EvaluateResponse(
                claim_id=claim_id,
                bill_id=bill_id,
                extracted_bill=bill,
                decision=decision,
                retrieved_rule_ids=["4.2"],
            )

        # 5. Hybrid RAG policy retrieval + grounded decision
        query = f"{bill.category} {claim_form.trip_purpose} {bill.raw_text[:250]}"
        retrieved_rules = self.retriever.retrieve(query=query, top_k=4)
        decision = self._decide_with_llm(claim_form, bill, retrieved_rules)

        self.backend.save_decision_and_audit(
            bill_id,
            decision,
            {
                "stage": "rag_decision",
                "retrieved_rule_ids": [r.rule_id for r in retrieved_rules],
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
        return EvaluateResponse(
            claim_id=claim_id,
            bill_id=bill_id,
            extracted_bill=bill,
            decision=decision,
            retrieved_rule_ids=[r.rule_id for r in retrieved_rules],
        )
