-- Migration 020: loans («وام‌ها», docs/accounting-rules.md section 27).
-- A loan is a debt, not income. loans holds the contract terms; loan_payments each payment split into principal and interest.
-- The interest part and the up-front fee are real rows in `expenses` (category «سود و کارمزد وام»), linked from the loan side
-- (fee_expense_id, interest_expense_id), so every report that reads expenses needs no special case. The schedule is computed
-- on read from these integers, never stored. Money is integer Rial; every day is a local calendar day "YYYY-MM-DD".

CREATE TABLE loans (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    lender               TEXT NOT NULL,
    received_day         TEXT NOT NULL,
    principal            INTEGER NOT NULL CHECK (principal > 0),
    upfront_fee          INTEGER NOT NULL DEFAULT 0 CHECK (upfront_fee >= 0),
    deposit_amount       INTEGER NOT NULL DEFAULT 0 CHECK (deposit_amount >= 0),
    deposit_released_day TEXT,
    installment_count    INTEGER NOT NULL CHECK (installment_count BETWEEN 1 AND 360),
    installment_amount   INTEGER NOT NULL CHECK (installment_amount > 0),
    first_due_day        TEXT NOT NULL,
    rate_bps             INTEGER CHECK (rate_bps IS NULL OR rate_bps BETWEEN 0 AND 100000),
    fee_expense_id       INTEGER UNIQUE REFERENCES expenses(id),
    note                 TEXT,
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT,
    CHECK (installment_count * installment_amount >= principal),
    CHECK (upfront_fee + deposit_amount < principal),
    CHECK ((upfront_fee = 0) = (fee_expense_id IS NULL)),
    CHECK (deposit_released_day IS NULL OR deposit_amount > 0)
);

CREATE TABLE loan_payments (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    loan_id             INTEGER NOT NULL REFERENCES loans(id),
    kind                TEXT NOT NULL CHECK (kind IN ('INSTALLMENT', 'EXTRA')),
    payment_day         TEXT NOT NULL,
    amount              INTEGER NOT NULL CHECK (amount > 0),
    principal_part      INTEGER NOT NULL CHECK (principal_part >= 0),
    interest_part       INTEGER NOT NULL CHECK (interest_part >= 0),
    interest_expense_id INTEGER UNIQUE REFERENCES expenses(id),
    note                TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT,
    CHECK (amount = principal_part + interest_part),
    CHECK ((interest_part = 0) = (interest_expense_id IS NULL))
);

CREATE INDEX idx_loan_payments_loan_day ON loan_payments(loan_id, payment_day, id);

CREATE TRIGGER trg_loans_updated_at
AFTER UPDATE OF lender, received_day, principal, upfront_fee, deposit_amount, deposit_released_day, installment_count,
                installment_amount, first_due_day, rate_bps, fee_expense_id, note ON loans
BEGIN
    UPDATE loans SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_loan_payments_updated_at
AFTER UPDATE OF loan_id, kind, payment_day, amount, principal_part, interest_part, interest_expense_id, note ON loan_payments
BEGIN
    UPDATE loan_payments SET updated_at = datetime('now') WHERE id = NEW.id;
END;

-- The expense category of loan interest and fees. An existing category of the same name is reused. The id is kept in settings
-- (internal key, not in VALID_SETTING_KEYS). Like the backfills of earlier migrations, these two rows write no audit row: the
-- INSERT audit triggers of the two tables are dropped while they go in and created again, with the same text, right after.
DROP TRIGGER trg_audit_expense_categories_ins;
DROP TRIGGER trg_audit_settings_ins;

INSERT INTO expense_categories (name, name_key)
SELECT 'سود و کارمزد وام', 'سود و کارمزد وام'
WHERE NOT EXISTS (SELECT 1 FROM expense_categories WHERE name = 'سود و کارمزد وام' OR name_key = 'سود و کارمزد وام');

INSERT INTO settings (key, value)
SELECT 'loan_expense_category_id', CAST(id AS TEXT) FROM expense_categories
WHERE name = 'سود و کارمزد وام' OR name_key = 'سود و کارمزد وام' ORDER BY id LIMIT 1;

CREATE TRIGGER trg_audit_expense_categories_ins AFTER INSERT ON expense_categories
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'expense_categories', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'name', NEW.name, 'is_active', NEW.is_active, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_settings_ins AFTER INSERT ON settings
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'settings', CAST(NEW.key AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('key', NEW.key, 'value', NEW.value), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- Audit triggers of the new tables (db/audit.py audit_trigger_sql output).

CREATE TRIGGER trg_audit_loans_ins AFTER INSERT ON loans
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'loans', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'lender', NEW.lender, 'received_day', NEW.received_day, 'principal', NEW.principal, 'upfront_fee', NEW.upfront_fee, 'deposit_amount', NEW.deposit_amount, 'deposit_released_day', NEW.deposit_released_day, 'installment_count', NEW.installment_count, 'installment_amount', NEW.installment_amount, 'first_due_day', NEW.first_due_day, 'rate_bps', NEW.rate_bps, 'fee_expense_id', NEW.fee_expense_id, 'note', NEW.note, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_loans_upd AFTER UPDATE ON loans
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'loans', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'lender' AS k, OLD.lender AS o, NEW.lender AS n
        UNION ALL SELECT 'received_day' AS k, OLD.received_day AS o, NEW.received_day AS n
        UNION ALL SELECT 'principal' AS k, OLD.principal AS o, NEW.principal AS n
        UNION ALL SELECT 'upfront_fee' AS k, OLD.upfront_fee AS o, NEW.upfront_fee AS n
        UNION ALL SELECT 'deposit_amount' AS k, OLD.deposit_amount AS o, NEW.deposit_amount AS n
        UNION ALL SELECT 'deposit_released_day' AS k, OLD.deposit_released_day AS o, NEW.deposit_released_day AS n
        UNION ALL SELECT 'installment_count' AS k, OLD.installment_count AS o, NEW.installment_count AS n
        UNION ALL SELECT 'installment_amount' AS k, OLD.installment_amount AS o, NEW.installment_amount AS n
        UNION ALL SELECT 'first_due_day' AS k, OLD.first_due_day AS o, NEW.first_due_day AS n
        UNION ALL SELECT 'rate_bps' AS k, OLD.rate_bps AS o, NEW.rate_bps AS n
        UNION ALL SELECT 'fee_expense_id' AS k, OLD.fee_expense_id AS o, NEW.fee_expense_id AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_loans_del AFTER DELETE ON loans
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'loans', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'lender', OLD.lender, 'received_day', OLD.received_day, 'principal', OLD.principal, 'upfront_fee', OLD.upfront_fee, 'deposit_amount', OLD.deposit_amount, 'deposit_released_day', OLD.deposit_released_day, 'installment_count', OLD.installment_count, 'installment_amount', OLD.installment_amount, 'first_due_day', OLD.first_due_day, 'rate_bps', OLD.rate_bps, 'fee_expense_id', OLD.fee_expense_id, 'note', OLD.note, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_loan_payments_ins AFTER INSERT ON loan_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'loan_payments', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'loan_id', NEW.loan_id, 'kind', NEW.kind, 'payment_day', NEW.payment_day, 'amount', NEW.amount, 'principal_part', NEW.principal_part, 'interest_part', NEW.interest_part, 'interest_expense_id', NEW.interest_expense_id, 'note', NEW.note, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_loan_payments_upd AFTER UPDATE ON loan_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'loan_payments', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'loan_id' AS k, OLD.loan_id AS o, NEW.loan_id AS n
        UNION ALL SELECT 'kind' AS k, OLD.kind AS o, NEW.kind AS n
        UNION ALL SELECT 'payment_day' AS k, OLD.payment_day AS o, NEW.payment_day AS n
        UNION ALL SELECT 'amount' AS k, OLD.amount AS o, NEW.amount AS n
        UNION ALL SELECT 'principal_part' AS k, OLD.principal_part AS o, NEW.principal_part AS n
        UNION ALL SELECT 'interest_part' AS k, OLD.interest_part AS o, NEW.interest_part AS n
        UNION ALL SELECT 'interest_expense_id' AS k, OLD.interest_expense_id AS o, NEW.interest_expense_id AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_loan_payments_del AFTER DELETE ON loan_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'loan_payments', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'loan_id', OLD.loan_id, 'kind', OLD.kind, 'payment_day', OLD.payment_day, 'amount', OLD.amount, 'principal_part', OLD.principal_part, 'interest_part', OLD.interest_part, 'interest_expense_id', OLD.interest_expense_id, 'note', OLD.note, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
