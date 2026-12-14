# Dataset Documentation (`DATA.md`)

## 1. Source & Licence
- **Source:** 100% synthetic data generated deterministically by [`scripts/generate_data.py`](scripts/generate_data.py) using `--seed 42`. No real employee, customer, vendor, or company data is used.
- **Licence:** Generated in-repo for Track A (Expense Claim Checker); free to use and reproduce via the generation script.

## 2. Dataset Size & Files
| File | Rows | Purpose | In Git? |
| :--- | :---: | :--- | :---: |
| `data/dev_claims.jsonl` | 65 | Development and error-analysis claims | Yes |
| `data/sealed_test.jsonl` | 35 | Held-out sealed test set (>= 30 required), split before any tuning | Yes |
| `data/claims_history.csv` | 50,000 | Synthetic historical claims for PostgreSQL indexing & `EXPLAIN ANALYZE` benchmarks | No (gitignored; recreated by `scripts/generate_data.py`) |

## 3. Fields
### `dev_claims.jsonl` & `sealed_test.jsonl`
Each JSONL line contains:
- `claim_uid` (`str`): Unique synthetic claim ID (`CLM-001` .. `CLM-100`).
- `scenario` (`str`): Scenario tag (`valid_meal`, `multi_meal_first`, `multi_meal_cap_exceeded`, `valid_cab_airport`, `valid_cab_late_night`, `daytime_non_airport_cab`, `valid_hotel`, `hotel_over_limit_no_approval`, `valid_train`, `outside_travel_dates`, `missing_fields`, `duplicate_original`, `duplicate_resubmission`).
- `claim_form` (`dict`): `employee_id`, `employee_grade` (`L1`–`L5`), `trip_purpose`, `travel_start`, `travel_end`, `manager_approval`, `is_airport_trip`.
- `bill_text` (`str`): Raw receipt/invoice text including vendor, bill number, date/time, amount, and GSTIN (or intentionally missing fields).
- `expected_decision` (`str`): Ground-truth label (`approve`, `reject`, `needs_more_info`).
- `expected_rule_id` (`str`): Policy rule ID from `data/policy.md` (`1.1`, `2.1`, `3.1`, `3.2`, `4.1`, `4.2`, `5.1`, `5.2`).

### `claims_history.csv`
- `employee_id`, `bill_date`, `vendor`, `bill_number`, `amount`, `category` (`meal`, `cab`, `hotel`, `train`).

## 4. How the Sealed Test Set Was Split
1. Claims are constructed as **atomic groups** so that paired stateful claims—specifically **multi-meal-per-day pairs** (same `employee_id` and `bill_date`) and **duplicate-bill pairs** (same `vendor`, `bill_number`, `bill_date`, `amount`)—are never split across dev and test.
2. Groups are shuffled deterministically with `random.Random(seed + 1)` (`seed=42`).
3. Groups are assigned to `data/sealed_test.jsonl` until at least 35 claims are reached (`35` sealed test claims), and all remaining groups go to `data/dev_claims.jsonl` (`65` dev claims).
4. The sealed test set was generated and committed before running evaluation or tuning.

## 5. Known Gaps & Biases
- **Template regularity:** Synthetic `bill_text` uses clean, structured receipt lines; real-world scanned PDFs/OCR often contain broken tables, multi-line addresses, or currency formatting noise.
- **Synthetic GSTINs:** GST numbers are format-valid 15-character Indian GSTINs sampled from a fixed synthetic pool rather than verified against the GST portal.
- **History distribution:** `claims_history.csv` samples 500 synthetic employees (`E1000`–`E1499`) across a 2-year window (`2024-01-01` + 0–730 days) with category weights `[0.45 meal, 0.30 cab, 0.15 hotel, 0.10 train]`.
