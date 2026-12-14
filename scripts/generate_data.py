"""Seeded synthetic data generator for Track A: Expense Claim Checker.

Generates:
1. ~100 realistic synthetic expense claims (meals, cabs, hotels, trains,
   messy missing-field cases, duplicate bills, and multi-meal-per-day cases),
   split without group leakage into:
     - data/dev_claims.jsonl   (~65 claims)
     - data/sealed_test.jsonl  (35 claims, >= 30 required)
2. 50,000 synthetic past claims in data/claims_history.csv for PostgreSQL
   indexing and query-plan benchmarking.

Usage:
    python scripts/generate_data.py --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

MEAL_VENDORS = [
    "Spice Garden Restaurant",
    "Cafe Brew Restaurant",
    "Dakshin Tiffin House",
    "Bistro Central Meal Co",
    "Green Leaf Lunch Kitchen",
]
CAB_VENDORS = [
    "City Cab Services",
    "Airport Cab Co",
    "Metro Taxi Rides",
    "QuickRide Cab Operators",
]
HOTEL_VENDORS = [
    "Grand Residency Hotel",
    "Civic Inn & Stay",
    "Horizon Business Hotel",
    "Emerald Suites Residency",
]
TRAIN_VENDORS = [
    "IRCTC Rail Connect",
    "Southern Rail Express",
    "Vande Bharat Rail Services",
]
GST_POOL = [
    "29ABCDE1234F1Z5",
    "29XYZPQ9876A1Z2",
    "27AAACS1234B1Z9",
    "33AABCU9603R1ZM",
    "07AAACR5055K1Z4",
]
GRADES = ["L1", "L2", "L3", "L4", "L5"]
PURPOSES = [
    "Client workshop",
    "Quarterly review meeting",
    "On-site system deployment",
    "Vendor audit visit",
    "Regional conference",
]


def _make_claim_form(
    rng: random.Random,
    emp_id: str,
    travel_start: date,
    travel_end: date,
    manager_approval: bool = False,
    is_airport_trip: bool = False,
) -> dict:
    return {
        "employee_id": emp_id,
        "employee_grade": rng.choice(GRADES),
        "trip_purpose": rng.choice(PURPOSES),
        "travel_start": travel_start.isoformat(),
        "travel_end": travel_end.isoformat(),
        "manager_approval": manager_approval,
        "is_airport_trip": is_airport_trip,
    }


def generate_synthetic_claims(seed: int = 42) -> list[list[dict]]:
    """Return claim groups (each group is 1 or 2 related claims that stay in the same split)."""
    rng = random.Random(seed)
    groups: list[list[dict]] = []
    idx = 1

    def next_id() -> str:
        nonlocal idx
        cid = f"CLM-{idx:03d}"
        idx += 1
        return cid

    base_date = date(2026, 10, 1)

    # 1. Single valid meal claims (approve, 1.1) - 18 claims
    for i in range(18):
        emp = f"E{100 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=3)
        b_date = t_start + timedelta(days=1)
        vendor = rng.choice(MEAL_VENDORS)
        bill_no = f"ML-{200 + i}"
        amt = rng.choice([280, 350, 420, 560, 690, 780])
        gst = rng.choice(GST_POOL)
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "valid_meal",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end),
                    "bill_text": (
                        f"{vendor}\nBill #{bill_no}\nDate: {b_date.isoformat()}\n"
                        f"Lunch Meal\nTotal: ₹{amt}\nGSTIN: {gst}"
                    ),
                    "expected_decision": "approve",
                    "expected_rule_id": "1.1",
                }
            ]
        )

    # 2. Multi-meal-per-day pairs (first approve 1.1, second reject 1.1) - 8 pairs = 16 claims
    for i in range(8):
        emp = f"E{200 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 18))
        t_end = t_start + timedelta(days=4)
        b_date = t_start + timedelta(days=1)
        form = _make_claim_form(rng, emp, t_start, t_end)
        amt1 = rng.choice([450, 500, 550])
        amt2 = rng.choice([380, 420, 460])  # amt1 + amt2 > 800
        v1, v2 = rng.sample(MEAL_VENDORS, 2)
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "multi_meal_first",
                    "claim_form": form,
                    "bill_text": (
                        f"{v1}\nBill #MM1-{i:02d}\nDate: {b_date.isoformat()} 13:10\n"
                        f"Lunch\nTotal: ₹{amt1}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "approve",
                    "expected_rule_id": "1.1",
                },
                {
                    "claim_uid": next_id(),
                    "scenario": "multi_meal_cap_exceeded",
                    "claim_form": form,
                    "bill_text": (
                        f"{v2}\nBill #MM2-{i:02d}\nDate: {b_date.isoformat()} 20:30\n"
                        f"Dinner\nTotal: ₹{amt2}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "reject",
                    "expected_rule_id": "1.1",
                },
            ]
        )

    # 3. Cab claims: after 9pm / airport (approve 2.1) vs daytime non-airport (reject 2.1) - 18 claims
    for i in range(10):
        emp = f"E{300 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=2)
        b_date = t_start + timedelta(days=1)
        is_airport = i % 2 == 0
        b_time = "14:20" if is_airport else rng.choice(["21:30", "22:45", "23:15", "05:10"])
        vendor = rng.choice(CAB_VENDORS)
        amt = rng.choice([420, 580, 740, 890])
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "valid_cab_airport" if is_airport else "valid_cab_late_night",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end, is_airport_trip=is_airport),
                    "bill_text": (
                        f"{vendor}\nReceipt #CB-{300 + i}\nDate: {b_date.isoformat()} {b_time}\n"
                        f"Fare: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "approve",
                    "expected_rule_id": "2.1",
                }
            ]
        )

    for i in range(8):
        emp = f"E{320 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=2)
        b_date = t_start + timedelta(days=1)
        b_time = rng.choice(["10:15", "13:40", "16:05", "18:30"])
        vendor = rng.choice(CAB_VENDORS)
        amt = rng.choice([260, 340, 490])
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "daytime_non_airport_cab",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end, is_airport_trip=False),
                    "bill_text": (
                        f"{vendor}\nReceipt #CBD-{i:02d}\nDate: {b_date.isoformat()} {b_time}\n"
                        f"Cab Ride\nFare: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "reject",
                    "expected_rule_id": "2.1",
                }
            ]
        )

    # 4. Hotel claims: <=4000 or >4000 with manager approval (3.1) vs >4000 without approval (3.2) - 16 claims
    for i in range(8):
        emp = f"E{400 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=3)
        b_date = t_start + timedelta(days=1)
        over_limit = i % 2 == 1
        amt = rng.choice([4600, 5200, 6100]) if over_limit else rng.choice([2800, 3200, 3900])
        vendor = rng.choice(HOTEL_VENDORS)
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "valid_hotel",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end, manager_approval=over_limit),
                    "bill_text": (
                        f"{vendor}\nInvoice #HT-{400 + i}\nDate: {b_date.isoformat()}\n"
                        f"Room Stay 1 Night\nTotal: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "approve",
                    "expected_rule_id": "3.1",
                }
            ]
        )

    for i in range(8):
        emp = f"E{420 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=3)
        b_date = t_start + timedelta(days=1)
        amt = rng.choice([4500, 5100, 5800, 6400])
        vendor = rng.choice(HOTEL_VENDORS)
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "hotel_over_limit_no_approval",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end, manager_approval=False),
                    "bill_text": (
                        f"{vendor}\nInvoice #HTR-{i:02d}\nDate: {b_date.isoformat()}\n"
                        f"Room Stay\nTotal: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "reject",
                    "expected_rule_id": "3.2",
                }
            ]
        )

    # 5. Train claims: valid (4.1) vs outside travel dates (4.2) - 12 claims
    for i in range(6):
        emp = f"E{500 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=4)
        b_date = t_start
        vendor = rng.choice(TRAIN_VENDORS)
        amt = rng.choice([980, 1250, 1650])
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "valid_train",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end),
                    "bill_text": (
                        f"{vendor}\nInvoice #TR-{500 + i}\nDate: {b_date.isoformat()}\n"
                        f"3AC Ticket PNR 452189\nTotal: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "approve",
                    "expected_rule_id": "4.1",
                }
            ]
        )

    for i in range(6):
        emp = f"E{520 + i}"
        t_start = base_date + timedelta(days=rng.randint(2, 20))
        t_end = t_start + timedelta(days=2)
        b_date = t_start - timedelta(days=2)  # outside approved window
        vendor = rng.choice(TRAIN_VENDORS)
        amt = rng.choice([1100, 1450])
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "outside_travel_dates",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end),
                    "bill_text": (
                        f"{vendor}\nInvoice #TRO-{i:02d}\nDate: {b_date.isoformat()}\n"
                        f"3AC Train Ticket\nTotal: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
                    ),
                    "expected_decision": "reject",
                    "expected_rule_id": "4.2",
                }
            ]
        )

    # 6. Messy missing-field cases (needs_more_info, 5.1): missing GST, missing amount, missing date - 10 claims
    for i in range(10):
        emp = f"E{600 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=2)
        b_date = t_start + timedelta(days=1)
        vendor = rng.choice(MEAL_VENDORS)
        if i % 3 == 0:
            # Missing GSTIN
            bill_txt = f"{vendor}\nBill #MS-{i:02d}\nDate: {b_date.isoformat()}\nLunch\nTotal: ₹480"
        elif i % 3 == 1:
            # Missing/unclear amount
            bill_txt = (
                f"{vendor}\nBill #MS-{i:02d}\nDate: {b_date.isoformat()}\n"
                f"Lunch\nTotal: ILLEGIBLE\nGSTIN: {rng.choice(GST_POOL)}"
            )
        else:
            # Missing date
            bill_txt = (
                f"{vendor}\nBill #MS-{i:02d}\nLunch\nTotal: ₹520\nGSTIN: {rng.choice(GST_POOL)}"
            )
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "missing_fields",
                    "claim_form": _make_claim_form(rng, emp, t_start, t_end),
                    "bill_text": bill_txt,
                    "expected_decision": "needs_more_info",
                    "expected_rule_id": "5.1",
                }
            ]
        )

    # 7. Duplicate bill pairs (first approve 1.1, second reject 5.2) - 5 pairs = 10 claims
    for i in range(5):
        emp = f"E{700 + i}"
        t_start = base_date + timedelta(days=rng.randint(0, 20))
        t_end = t_start + timedelta(days=3)
        b_date = t_start + timedelta(days=1)
        form = _make_claim_form(rng, emp, t_start, t_end)
        vendor = rng.choice(MEAL_VENDORS)
        amt = rng.choice([310, 440, 520])
        bill_txt = (
            f"{vendor}\nBill #DUP-{i:02d}\nDate: {b_date.isoformat()}\n"
            f"Dinner\nTotal: ₹{amt}\nGSTIN: {rng.choice(GST_POOL)}"
        )
        groups.append(
            [
                {
                    "claim_uid": next_id(),
                    "scenario": "duplicate_original",
                    "claim_form": form,
                    "bill_text": bill_txt,
                    "expected_decision": "approve",
                    "expected_rule_id": "1.1",
                },
                {
                    "claim_uid": next_id(),
                    "scenario": "duplicate_resubmission",
                    "claim_form": form,
                    "bill_text": bill_txt,
                    "expected_decision": "reject",
                    "expected_rule_id": "5.2",
                },
            ]
        )

    return groups


def split_groups(
    groups: list[list[dict]], seed: int = 42, min_test_claims: int = 35
) -> tuple[list[dict], list[dict]]:
    """Split claim groups into dev and sealed test without breaking paired claims."""
    rng = random.Random(seed + 1)
    shuffled = list(groups)
    rng.shuffle(shuffled)

    test_claims: list[dict] = []
    dev_claims: list[dict] = []

    for grp in shuffled:
        if len(test_claims) < min_test_claims:
            test_claims.extend(grp)
        else:
            dev_claims.extend(grp)

    return dev_claims, test_claims


def generate_claims_history_csv(output_path: Path, n_rows: int = 50_000, seed: int = 42) -> None:
    """Generate 50,000 synthetic historical claims for SQL indexing benchmarks."""
    rng = random.Random(seed + 2)
    employees = [f"E{1000 + i}" for i in range(500)]
    vendors_by_cat = {
        "meal": MEAL_VENDORS,
        "cab": CAB_VENDORS,
        "hotel": HOTEL_VENDORS,
        "train": TRAIN_VENDORS,
    }
    categories = ["meal", "cab", "hotel", "train"]
    weights = [0.45, 0.30, 0.15, 0.10]
    start_date = date(2024, 1, 1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["employee_id", "bill_date", "vendor", "bill_number", "amount", "category"])
        for i in range(n_rows):
            cat = rng.choices(categories, weights=weights, k=1)[0]
            emp = rng.choice(employees)
            b_date = start_date + timedelta(days=rng.randint(0, 730))
            vendor = rng.choice(vendors_by_cat[cat])
            bill_no = f"H-{cat[:2].upper()}-{i:06d}"
            if cat == "meal":
                amt = round(rng.uniform(120, 950), 2)
            elif cat == "cab":
                amt = round(rng.uniform(150, 1200), 2)
            elif cat == "hotel":
                amt = round(rng.uniform(1800, 6500), 2)
            else:
                amt = round(rng.uniform(600, 2800), 2)
            writer.writerow([emp, b_date.isoformat(), vendor, bill_no, f"{amt:.2f}", cat])


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic claims and 50k history rows.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--history-rows", type=int, default=50_000)
    args = parser.parse_args()

    groups = generate_synthetic_claims(seed=args.seed)
    dev_claims, sealed_test = split_groups(groups, seed=args.seed, min_test_claims=35)

    _write_jsonl(DATA_DIR / "dev_claims.jsonl", dev_claims)
    _write_jsonl(DATA_DIR / "sealed_test.jsonl", sealed_test)
    generate_claims_history_csv(DATA_DIR / "claims_history.csv", n_rows=args.history_rows, seed=args.seed)

    print(
        f"Generated {len(dev_claims)} dev claims, {len(sealed_test)} sealed test claims, "
        f"and {args.history_rows} claims_history rows (seed={args.seed})."
    )


if __name__ == "__main__":
    main()
