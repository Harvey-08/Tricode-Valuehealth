"""Shared Pydantic v2 contracts for Track A: Expense Claim Checker."""

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field


CategoryType = Literal["meal", "cab", "hotel", "train"]
DecisionType = Literal["approve", "reject", "needs_more_info"]


class ClaimForm(BaseModel):
    """Structured metadata submitted by the employee alongside a bill."""

    employee_id: str = Field(..., min_length=1, description="Unique employee identifier")
    employee_grade: str = Field(..., min_length=1, description="Employee grade, e.g., L1-L5")
    trip_purpose: str = Field(..., min_length=1, description="Business reason for the expense")
    travel_start: date
    travel_end: date
    manager_approval: bool = False
    is_airport_trip: bool = False


class ExtractedBill(BaseModel):
    """Structured fields extracted from a raw bill PDF or text."""

    vendor: Optional[str] = Field(default=None, description="Merchant or vendor name")
    bill_number: Optional[str] = Field(default=None, description="Invoice or receipt number")
    bill_date: Optional[date] = Field(default=None, description="Date printed on the bill")
    amount: Optional[float] = Field(default=None, description="Total billed amount in INR")
    category: Optional[CategoryType] = Field(default=None, description="Expense category")
    gst_number: Optional[str] = Field(default=None, description="15-char Indian GSTIN if present")
    bill_time: Optional[str] = Field(default=None, description="24h HH:MM time if printed on bill")
    raw_text: str = Field(default="", description="Original extracted text")


class PolicyRule(BaseModel):
    """A single numbered rule parsed from the reimbursement policy."""

    rule_id: str = Field(..., description="Rule identifier, e.g., '1.1'")
    category: str = Field(..., description="Policy section or category")
    text: str = Field(..., description="Full rule text")


class DecisionOutput(BaseModel):
    """Final auditable decision for an expense claim."""

    decision: DecisionType
    rule_id: str = Field(..., description="Policy rule number relied upon, e.g., '1.1'")
    reason: str = Field(..., min_length=1, description="Concise one-line justification")
    missing_fields: list[str] = Field(default_factory=list)


class EvaluateRequest(BaseModel):
    """API request payload for evaluating a single claim."""

    claim_form: ClaimForm
    bill_text: Optional[str] = Field(default=None, description="Raw bill text if not uploading a PDF")
    bill_pdf_base64: Optional[str] = Field(default=None, description="Optional base64-encoded PDF bill")


class EvaluateResponse(BaseModel):
    """API response payload returned by POST /claims/evaluate."""

    claim_id: Optional[int] = None
    bill_id: Optional[int] = None
    extracted_bill: ExtractedBill
    decision: DecisionOutput
    retrieved_rule_ids: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    """Health check response."""

    status: Literal["ok", "degraded"]
    database: Literal["connected", "unavailable"]


class VersionResponse(BaseModel):
    """Service version metadata."""

    commit_sha: str
    model_version: str
