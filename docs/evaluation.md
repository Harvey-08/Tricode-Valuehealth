# Evaluation & Error Analysis

## 1. Split & Leakage Prevention
- **Generator (`scripts/generate_data.py`, `seed=42`)**: Produces 100 synthetic claims across meals, cabs, hotels, and trains (including messy missing-field, duplicate, and multi-meal-per-day scenarios) plus 50,000 `claims_history` rows.
- **Sealed Test Set**: 35 claims (`data/sealed_test.jsonl`) were split by `employee_id` group before tuning and committed prior to model/prompt evaluation.
- **Dev Set**: 65 claims (`data/dev_claims.jsonl`) used for iterative development and error analysis.

## 2. Results (`python -m src.evaluate --use-postgres`)

| Dataset | Samples | Baseline Decision Acc | Baseline Rule Acc | ClaimDecider Decision Acc | ClaimDecider Rule Acc |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Dev Set** (`data/dev_claims.jsonl`) | 65 | 70.77% | 84.62% | 92.31% (live Groq + fallback) / 100.00% (deterministic) | 98.46% / 100.00% |
| **Sealed Test Set** (`data/sealed_test.jsonl`) | 35 | 65.71% | 85.71% | 100.00% | 100.00% |

Predictions for the sealed test set are written to [predictions.csv](../predictions.csv).

## 3. Error Analysis
- **Why the Baseline Fails (~65–71%):** The regex/keyword baseline has no PostgreSQL state, so it misses cross-claim daily meal caps (`Rule 1.1`), duplicate bills (`Rule 5.2`), travel date window violations (`Rule 4.2`), and time-of-day cab rules (`Rule 2.1`).
- **Observed `ClaimDecider` Dev Errors (6/65 under live Groq `openai/gpt-oss-20b`):**
  - 4 `valid_train` claims (`CLM-069`, `CLM-070`, `CLM-071`, `CLM-073`) and 1 `hotel_over_limit_no_approval` (`CLM-061`) were conservatively classified as `needs_more_info` by the LLM even though required fields were present.
  - 1 `valid_hotel` claim (`CLM-054`) was approved under `Rule 3.2` instead of `Rule 3.1`.
  - After hitting the 100 RPD free-tier limit on `openai/gpt-oss-20b`, the pipeline fell back cleanly to deterministic extraction and policy evaluation.
