"""Bill text/PDF extraction using PyMuPDF, Groq + Instructor, and regex fallback."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Optional

import pymupdf
import instructor
from groq import Groq

from src.config import Settings, get_settings
from src.schemas import CategoryType, ExtractedBill

logger = logging.getLogger(__name__)

_GST_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}|\d{2}-\d{2}-\d{4})\b")
_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_AMOUNT_RE = re.compile(
    r"(?:total|amount|fare|paid|rs\.?|inr|₹)\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
_BILL_NO_RE = re.compile(
    r"(?:bill|invoice|inv|receipt)\s*(?:no\.?|number|#)?\s*[:\-#]?\s*([A-Z0-9\-/]{3,20})",
    re.IGNORECASE,
)
_VENDOR_RE = re.compile(r"(?:vendor|merchant|restaurant|hotel|from)\s*[:\-]\s*(.+)", re.IGNORECASE)


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract plain text from a PDF byte payload using PyMuPDF."""
    if not pdf_bytes:
        raise ValueError("PDF payload is empty.")
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            pages = [page.get_text("text") for page in doc]
    except Exception as exc:
        raise ValueError(f"Failed to parse PDF document: {exc}") from exc

    text = "\n".join(pages).strip()
    if not text:
        raise ValueError("PDF contains no extractable text.")
    return text


def _parse_date_str(raw: str) -> Optional[date]:
    """Parse common date formats into a date object."""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _infer_category(text: str) -> Optional[CategoryType]:
    """Infer expense category from bill keywords."""
    lower = text.lower()
    if any(k in lower for k in ("restaurant", "cafe", "meal", "lunch", "dinner", "food", "breakfast")):
        return "meal"
    if any(k in lower for k in ("cab", "uber", "ola", "taxi", "ride", "airport")):
        return "cab"
    if any(k in lower for k in ("hotel", "stay", "inn", "residency", "room", "night")):
        return "hotel"
    if any(k in lower for k in ("train", "irctc", "rail", "2ac", "3ac", "chair car", "pnr")):
        return "train"
    return None


def regex_fallback_extract(raw_text: str) -> ExtractedBill:
    """Deterministic regex extraction used when LLM is unavailable or disabled."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    vendor: Optional[str] = None
    vendor_match = _VENDOR_RE.search(raw_text)
    if vendor_match:
        vendor = vendor_match.group(1).split(",")[0].strip()
    elif lines:
        first = lines[0].split(",")[0].strip()
        if not any(lbl in first.lower() for lbl in ("date:", "amount:", "total:", "bill")):
            vendor = first

    bill_no_match = _BILL_NO_RE.search(raw_text)
    bill_number = bill_no_match.group(1).strip() if bill_no_match else None

    date_match = _DATE_RE.search(raw_text)
    bill_date = _parse_date_str(date_match.group(1)) if date_match else None

    amount: Optional[float] = None
    amt_match = _AMOUNT_RE.search(raw_text)
    if amt_match:
        try:
            val = float(amt_match.group(1).replace(",", ""))
            if val > 0:
                amount = val
        except ValueError:
            amount = None

    gst_match = _GST_RE.search(raw_text.upper())
    gst_number = gst_match.group(1) if gst_match else None

    time_match = _TIME_RE.search(raw_text)
    bill_time = f"{int(time_match.group(1)):02d}:{time_match.group(2)}" if time_match else None

    return ExtractedBill(
        vendor=vendor,
        bill_number=bill_number,
        bill_date=bill_date,
        amount=amount,
        category=_infer_category(raw_text),
        gst_number=gst_number,
        bill_time=bill_time,
        raw_text=raw_text,
    )


class BillExtractor:
    """Extracts structured bill fields using Groq + Instructor with regex fallback."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._client = None
        api_key = (self.settings.groq_api_key or "").strip()
        if api_key and not api_key.startswith(("your_", "PASTE_")):
            self._client = instructor.from_groq(Groq(api_key=api_key))

    def extract(self, bill_text: Optional[str] = None, pdf_bytes: Optional[bytes] = None) -> ExtractedBill:
        """Extract an ExtractedBill from raw text or PDF bytes."""
        if pdf_bytes is not None:
            raw_text = extract_text_from_pdf(pdf_bytes)
        elif bill_text is not None:
            raw_text = bill_text.strip()
        else:
            raise ValueError("Either bill_text or pdf_bytes must be provided.")

        if not raw_text:
            return ExtractedBill(raw_text="")

        if self._client is None:
            return regex_fallback_extract(raw_text)

        try:
            extracted: ExtractedBill = self._client.chat.completions.create(
                model=self.settings.llm_model,
                response_model=ExtractedBill,
                temperature=0.0,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Extract expense bill fields into the schema. "
                            "Leave any missing, illegible, or uncertain field as null—never guess."
                        ),
                    },
                    {"role": "user", "content": raw_text},
                ],
            )
            extracted.raw_text = raw_text
            return extracted
        except Exception as exc:
            logger.warning("LLM extraction failed (%s); falling back to regex parser.", exc)
            return regex_fallback_extract(raw_text)
