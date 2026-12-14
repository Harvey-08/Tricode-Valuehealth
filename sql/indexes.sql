-- Indexes for Track A: Expense Claim Checker
-- Only indexes verified in EXPLAIN ANALYZE query plans on claims_history.

-- (a) Claims by employee_id and bill_date range
CREATE INDEX IF NOT EXISTS idx_claims_history_emp_date
    ON claims_history (employee_id, bill_date);

-- (b) Duplicate bill check across (vendor, bill_number, bill_date, amount)
CREATE INDEX IF NOT EXISTS idx_claims_history_dedup
    ON claims_history (vendor, bill_number, bill_date, amount);
