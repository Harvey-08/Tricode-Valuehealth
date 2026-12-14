"""FastAPI application for Track A: Expense Claim Checker."""

from __future__ import annotations

import base64
import binascii
import logging
import subprocess
from functools import lru_cache

from fastapi import FastAPI, HTTPException

from src.config import get_settings
from src.decider import ClaimDecider
from src.schemas import (
    EvaluateRequest,
    EvaluateResponse,
    HealthResponse,
    PolicyRule,
    VersionResponse,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")

app = FastAPI(
    title="Expense Claim Checker API (Track A)",
    version="0.1.0",
    description="Extracts expense bills, enforces SQL policy rules, and cites reimbursement rules via Hybrid RAG.",
)


@lru_cache
def get_decider() -> ClaimDecider:
    """Create and cache a ClaimDecider instance, using Postgres when reachable."""
    settings = get_settings()
    backend = None
    try:
        from src.rules_sql import PostgresRulesBackend

        pg = PostgresRulesBackend(database_url=settings.database_url)
        if pg.ping():
            backend = pg
    except Exception:
        backend = None
    return ClaimDecider(backend=backend, settings=settings)


def _get_git_sha() -> str:
    """Return short git commit SHA or 'uncommitted' if no commits exist yet."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out or "uncommitted"
    except Exception:
        return "uncommitted"


@app.get("/health", response_model=HealthResponse, tags=["ops"])
def health() -> HealthResponse:
    """Check service and database backend readiness."""
    decider = get_decider()
    db_ok = decider.backend.ping()
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database="connected" if db_ok else "unavailable",
    )


@app.get("/version", response_model=VersionResponse, tags=["ops"])
def version() -> VersionResponse:
    """Return current git commit SHA and configured LLM model version."""
    settings = get_settings()
    return VersionResponse(
        commit_sha=_get_git_sha(),
        model_version=settings.llm_model,
    )


@app.get("/policy/rules", response_model=list[PolicyRule], tags=["policy"])
def list_policy_rules() -> list[PolicyRule]:
    """Return all parsed reimbursement policy rules."""
    return get_decider().retriever.rules


@app.post("/claims/evaluate", response_model=EvaluateResponse, tags=["claims"])
def evaluate_claim(payload: EvaluateRequest) -> EvaluateResponse:
    """Evaluate a submitted expense claim against the reimbursement policy."""
    pdf_bytes: bytes | None = None
    if payload.bill_pdf_base64:
        try:
            pdf_bytes = base64.b64decode(payload.bill_pdf_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 PDF payload: {exc}") from exc

    if not payload.bill_text and pdf_bytes is None:
        raise HTTPException(status_code=400, detail="Provide either bill_text or bill_pdf_base64.")

    try:
        return get_decider().evaluate(
            claim_form=payload.claim_form,
            bill_text=payload.bill_text,
            pdf_bytes=pdf_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
