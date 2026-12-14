-- Track A: Expense Claim Checker - PostgreSQL Schema
-- Lean relational schema with strict CHECK constraints, UNIQUE duplicate guard,
-- JSONB raw extraction storage, and 50k-row claims_history table for indexing benchmarks.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS policy_rules (
    rule_id   TEXT PRIMARY KEY,
    category  TEXT NOT NULL,
    rule_text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claims (
    claim_id         SERIAL PRIMARY KEY,
    employee_id      TEXT NOT NULL,
    employee_grade   TEXT NOT NULL,
    trip_purpose     TEXT NOT NULL,
    travel_start     DATE NOT NULL,
    travel_end       DATE NOT NULL,
    manager_approval BOOLEAN NOT NULL DEFAULT FALSE,
    is_airport_trip  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (travel_end >= travel_start)
);

CREATE TABLE IF NOT EXISTS bills (
    bill_id       SERIAL PRIMARY KEY,
    claim_id      INTEGER NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    vendor        TEXT NOT NULL,
    bill_number   TEXT NOT NULL,
    bill_date     DATE NOT NULL,
    amount        NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    category      TEXT NOT NULL CHECK (category IN ('meal', 'cab', 'hotel', 'train')),
    gst_number    TEXT,
    bill_time     TEXT,
    raw_extracted JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_bills_dedup UNIQUE (vendor, bill_number, bill_date, amount)
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id SERIAL PRIMARY KEY,
    bill_id     INTEGER UNIQUE REFERENCES bills(bill_id) ON DELETE CASCADE,
    decision    TEXT NOT NULL CHECK (decision IN ('approve', 'reject', 'needs_more_info')),
    rule_id     TEXT NOT NULL,
    reason      TEXT NOT NULL,
    decided_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id     SERIAL PRIMARY KEY,
    bill_id    INTEGER REFERENCES bills(bill_id) ON DELETE SET NULL,
    step_name  TEXT NOT NULL,
    details    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Large synthetic history table (~50,000 rows) used for query-plan & indexing benchmarks
CREATE TABLE IF NOT EXISTS claims_history (
    id          SERIAL PRIMARY KEY,
    employee_id TEXT NOT NULL,
    bill_date   DATE NOT NULL,
    vendor      TEXT NOT NULL,
    bill_number TEXT NOT NULL,
    amount      NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    category    TEXT NOT NULL CHECK (category IN ('meal', 'cab', 'hotel', 'train'))
);
