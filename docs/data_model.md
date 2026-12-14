# Data Model, Indexing & Partitioning Design

## 1. Store Choice: PostgreSQL 16 (`pgvector/pgvector:pg16`)
We chose **PostgreSQL 16** because the Expense Claim Checker requires:
1. **Strict relational integrity & constraints** (`CHECK` constraints on amounts, categories, and decisions; foreign keys linking `claims -> bills -> decisions -> audit_logs`).
2. **Database-enforced duplicate prevention** via `CONSTRAINT uq_bills_dedup UNIQUE (vendor, bill_number, bill_date, amount)` on `bills`, caught explicitly via `psycopg2.errors.UniqueViolation`.
3. **Cross-claim SQL aggregation** for the daily meal cap using `SUM(b.amount) OVER (PARTITION BY c.employee_id, b.bill_date)`.
4. **ACID transactions** so `decisions` and `audit_logs` are committed atomically (`with conn:` in `src/rules_sql.py`).
5. **Hybrid JSONB + relational storage** (`raw_extracted JSONB` on `bills`, `details JSONB` on `audit_logs`).

## 2. Schema Overview (`sql/schema.sql`)
- **`policy_rules`**: `rule_id TEXT PRIMARY KEY`, `category TEXT`, `rule_text TEXT`.
- **`claims`**: `claim_id SERIAL PRIMARY KEY`, `employee_id`, `employee_grade`, `trip_purpose`, `travel_start`, `travel_end` (`CHECK (travel_end >= travel_start)`), `manager_approval`, `is_airport_trip`, `created_at`.
- **`bills`**: `bill_id SERIAL PRIMARY KEY`, `claim_id INTEGER REFERENCES claims(claim_id) ON DELETE CASCADE`, `vendor`, `bill_number`, `bill_date`, `amount NUMERIC(10,2) CHECK (amount > 0)`, `category CHECK (category IN ('meal','cab','hotel','train'))`, `gst_number`, `bill_time`, `raw_extracted JSONB`, `CONSTRAINT uq_bills_dedup UNIQUE (vendor, bill_number, bill_date, amount)`.
- **`decisions`**: `decision_id SERIAL PRIMARY KEY`, `bill_id INTEGER UNIQUE REFERENCES bills(bill_id) ON DELETE CASCADE`, `decision CHECK (decision IN ('approve','reject','needs_more_info'))`, `rule_id`, `reason`, `decided_at`.
- **`audit_logs`**: `log_id SERIAL PRIMARY KEY`, `bill_id INTEGER REFERENCES bills(bill_id) ON DELETE SET NULL`, `step_name`, `details JSONB`, `created_at`.
- **`claims_history`**: `id SERIAL PRIMARY KEY`, `employee_id`, `bill_date`, `vendor`, `bill_number`, `amount`, `category` (seeded with 50,000 rows for query-plan benchmarking).

## 3. Indexing Rationale (`sql/indexes.sql`) & `EXPLAIN ANALYZE`
`sql/indexes.sql` defines **only** the two indexes verified by `scripts/benchmark_queries.py` on the 50,000-row `claims_history` table:

1. **`idx_claims_history_emp_date` on `(employee_id, bill_date)`**:
   - Serves Query (a): `WHERE employee_id = %s AND bill_date BETWEEN %s AND %s`.
   - **Before index:** PostgreSQL performs a full `Seq Scan on claims_history` across all 50,000 rows.
   - **After index:** PostgreSQL uses `Index Scan` / `Bitmap Index Scan` on `idx_claims_history_emp_date`, reading only the matching employee's date range.
2. **`idx_claims_history_dedup` on `(vendor, bill_number, bill_date, amount)`**:
   - Serves Query (b): duplicate bill lookup `WHERE vendor = %s AND bill_number = %s AND bill_date = %s AND amount = %s`.
   - **Before index:** `Seq Scan on claims_history` (or parallel seq scan) across 50,000 rows.
   - **After index:** `Index Only Scan` / `Index Scan using idx_claims_history_dedup` with O(log N) lookup.

To reproduce and inspect the live `EXPLAIN ANALYZE` plans against your local PostgreSQL container:
```bash
docker compose up -d
python scripts/seed_db.py
python scripts/benchmark_queries.py
```

### Observed `EXPLAIN ANALYZE` Output (50,000 rows)
- **Query (a) — `employee_id + bill_date` range:**
  - Before (`Seq Scan on claims_history`, `Rows Removed by Filter: 49972`): **3.758 ms**
  - After (`Bitmap Index Scan on idx_claims_history_emp_date`): **0.077 ms** (~49x faster)
- **Query (b) — Duplicate bill check:**
  - Before (`Seq Scan on claims_history`, `Rows Removed by Filter: 49999`): **5.051 ms**
  - After (`Index Scan using idx_claims_history_dedup`): **0.043 ms** (~117x faster)

## 4. Partitioning Design at 50 Million Rows
At 50M rows, single-table B-tree indexes grow large in memory and vacuum/maintenance times degrade. We would apply **PostgreSQL declarative RANGE partitioning by `bill_date` (monthly)** on `claims_history` (and `bills` if historical retention grows):

```sql
CREATE TABLE claims_history_part (
    id          BIGSERIAL,
    employee_id TEXT NOT NULL,
    bill_date   DATE NOT NULL,
    vendor      TEXT NOT NULL,
    bill_number TEXT NOT NULL,
    amount      NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    category    TEXT NOT NULL CHECK (category IN ('meal', 'cab', 'hotel', 'train')),
    PRIMARY KEY (id, bill_date)
) PARTITION BY RANGE (bill_date);

CREATE TABLE claims_history_2026_10 PARTITION OF claims_history_part
    FOR VALUES FROM ('2026-10-01') TO ('2026-11-01');
```

### Trade-offs
- **Speeds up:**
  - Date-bounded employee queries (`WHERE employee_id = %s AND bill_date BETWEEN ...`) via **partition pruning** (only 1–2 monthly partitions scanned).
  - Duplicate checks that include `bill_date` (`WHERE vendor = ... AND bill_number = ... AND bill_date = ... AND amount = ...`), which prune directly to a single monthly partition's local index.
  - Data archival/retention (`DROP TABLE claims_history_2024_01` instead of expensive `DELETE`).
- **Slows down:**
  - Queries without a `bill_date` predicate (must scan all partitions).
  - Global uniqueness constraints that omit `bill_date` (PostgreSQL requires the partition key `bill_date` to be part of any `PRIMARY KEY` or `UNIQUE` constraint—satisfied here because `uq_bills_dedup` already includes `bill_date`).
