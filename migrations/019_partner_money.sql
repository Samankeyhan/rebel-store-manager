-- ============================================================
-- Partner money: withdrawals and deposits, share history, closings, bank balances (docs/accounting-rules.md section 11)
--
-- partner_share_sets / partner_share_lines: who gets which share from the first day of a Jalali month (basis points,
-- 35% = 3500; a set sums to 10000, checked in db/). partner_movements: a WITHDRAWAL or DEPOSIT of a partner, any day.
-- period_closings: «بستن دوره», the closed days and the profit of the period as it was then. bank_balances: the money
-- in the bank at the end of a Jalali month.
--
-- Conversion of the old payouts (profit_distributions / distribution_shares, kept as read-only history and never
-- deleted): every share becomes a withdrawal of its partner, amount and moment (distribution_share_id names it), every
-- payout becomes a closing of its period (distribution_id names it; snapshot = total_profit_available; no
-- distributable snapshot was taken). The first share set (from 1 Farvardin 1405 = 2026-03-21) is made from the active
-- partners' percentages when they sum to exactly 100.
--
-- The rows inserted here are written before the audit triggers exist, so they are not in audit_log (like rows that
-- existed before migration 012); the link columns say where they came from.
-- ============================================================

CREATE TABLE partner_share_sets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    effective_from  TEXT NOT NULL UNIQUE,
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT
);

CREATE TABLE partner_share_lines (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id          INTEGER NOT NULL REFERENCES partner_share_sets(id) ON DELETE CASCADE,
    partner_id      INTEGER NOT NULL REFERENCES partners(id) ON DELETE RESTRICT,
    basis_points    INTEGER NOT NULL CHECK (basis_points BETWEEN 1 AND 10000),
    UNIQUE (set_id, partner_id)
);

CREATE TABLE partner_movements (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    partner_id              INTEGER NOT NULL REFERENCES partners(id) ON DELETE RESTRICT,
    kind                    TEXT NOT NULL CHECK (kind IN ('WITHDRAWAL', 'DEPOSIT')),
    amount                  INTEGER NOT NULL CHECK (amount > 0),
    movement_date           TEXT NOT NULL,
    note                    TEXT,
    distribution_share_id   INTEGER UNIQUE REFERENCES distribution_shares(id) ON DELETE RESTRICT,
    created_at              TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at              TEXT
);

CREATE TABLE period_closings (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    period_start                TEXT NOT NULL,
    period_end                  TEXT NOT NULL,
    closed_at                   TEXT NOT NULL DEFAULT (datetime('now')),
    net_profit_at_closing       INTEGER NOT NULL,
    distributable_at_closing    INTEGER,
    note                        TEXT,
    reopened_at                 TEXT,
    reopen_note                 TEXT,
    distribution_id             INTEGER UNIQUE REFERENCES profit_distributions(id) ON DELETE RESTRICT,
    updated_at                  TEXT
);

CREATE TABLE bank_balances (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    jalali_year                 INTEGER NOT NULL,
    jalali_month                INTEGER NOT NULL CHECK (jalali_month BETWEEN 1 AND 12),
    balance_day                 TEXT NOT NULL,
    amount                      INTEGER NOT NULL CHECK (amount >= 0),
    materials_value_at_cost     INTEGER NOT NULL CHECK (materials_value_at_cost >= 0),
    products_value_at_cost      INTEGER NOT NULL CHECK (products_value_at_cost >= 0),
    stock_valued_at             TEXT NOT NULL,
    note                        TEXT,
    created_at                  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at                  TEXT,
    UNIQUE (jalali_year, jalali_month)
);

CREATE INDEX idx_partner_share_lines_partner_id ON partner_share_lines(partner_id);
CREATE INDEX idx_partner_movements_partner_id ON partner_movements(partner_id);
CREATE INDEX idx_partner_movements_movement_date ON partner_movements(movement_date);
CREATE INDEX idx_period_closings_period_end ON period_closings(period_end);

INSERT INTO period_closings (period_start, period_end, closed_at, net_profit_at_closing, note, distribution_id)
SELECT period_start, period_end, distribution_date, total_profit_available, notes, id
FROM profit_distributions
ORDER BY period_end, id;

INSERT INTO partner_movements (partner_id, kind, amount, movement_date, note, distribution_share_id)
SELECT s.partner_id, 'WITHDRAWAL', s.amount, d.distribution_date, d.notes, s.id
FROM distribution_shares AS s
JOIN profit_distributions AS d ON d.id = s.distribution_id
WHERE s.amount > 0
ORDER BY d.distribution_date, s.id;

INSERT INTO partner_share_sets (effective_from)
SELECT '2026-03-21'
WHERE (SELECT COALESCE(SUM(CAST(ROUND(current_percentage * 100) AS INTEGER)), 0) FROM partners WHERE is_active = 1) = 10000
  AND NOT EXISTS (SELECT 1 FROM partners WHERE is_active = 1 AND ROUND(current_percentage * 100) < 1);

INSERT INTO partner_share_lines (set_id, partner_id, basis_points)
SELECT s.id, p.id, CAST(ROUND(p.current_percentage * 100) AS INTEGER)
FROM partner_share_sets AS s
JOIN partners AS p ON p.is_active = 1
ORDER BY p.id;

CREATE TRIGGER trg_partner_share_sets_updated_at
AFTER UPDATE OF effective_from, note ON partner_share_sets
BEGIN
    UPDATE partner_share_sets SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_partner_movements_updated_at
AFTER UPDATE OF partner_id, kind, amount, movement_date, note ON partner_movements
BEGIN
    UPDATE partner_movements SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_period_closings_updated_at
AFTER UPDATE OF reopened_at, reopen_note, note ON period_closings
BEGIN
    UPDATE period_closings SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE TRIGGER trg_bank_balances_updated_at
AFTER UPDATE OF amount, note ON bank_balances
BEGIN
    UPDATE bank_balances SET updated_at = datetime('now') WHERE id = NEW.id;
END;

-- Audit triggers of the new tables (db/audit.py audit_trigger_sql output), created after the conversion inserts.

CREATE TRIGGER trg_audit_partner_share_sets_ins AFTER INSERT ON partner_share_sets
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'partner_share_sets', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'effective_from', NEW.effective_from, 'note', NEW.note, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_partner_share_sets_upd AFTER UPDATE ON partner_share_sets
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'partner_share_sets', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'effective_from' AS k, OLD.effective_from AS o, NEW.effective_from AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_partner_share_sets_del AFTER DELETE ON partner_share_sets
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'partner_share_sets', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'effective_from', OLD.effective_from, 'note', OLD.note, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_partner_share_lines_ins AFTER INSERT ON partner_share_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'partner_share_lines', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'set_id', NEW.set_id, 'partner_id', NEW.partner_id, 'basis_points', NEW.basis_points), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_partner_share_lines_upd AFTER UPDATE ON partner_share_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'partner_share_lines', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'set_id' AS k, OLD.set_id AS o, NEW.set_id AS n
        UNION ALL SELECT 'partner_id' AS k, OLD.partner_id AS o, NEW.partner_id AS n
        UNION ALL SELECT 'basis_points' AS k, OLD.basis_points AS o, NEW.basis_points AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_partner_share_lines_del AFTER DELETE ON partner_share_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'partner_share_lines', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'set_id', OLD.set_id, 'partner_id', OLD.partner_id, 'basis_points', OLD.basis_points), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_partner_movements_ins AFTER INSERT ON partner_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'partner_movements', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'partner_id', NEW.partner_id, 'kind', NEW.kind, 'amount', NEW.amount, 'movement_date', NEW.movement_date, 'note', NEW.note, 'distribution_share_id', NEW.distribution_share_id, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_partner_movements_upd AFTER UPDATE ON partner_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'partner_movements', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'partner_id' AS k, OLD.partner_id AS o, NEW.partner_id AS n
        UNION ALL SELECT 'kind' AS k, OLD.kind AS o, NEW.kind AS n
        UNION ALL SELECT 'amount' AS k, OLD.amount AS o, NEW.amount AS n
        UNION ALL SELECT 'movement_date' AS k, OLD.movement_date AS o, NEW.movement_date AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'distribution_share_id' AS k, OLD.distribution_share_id AS o, NEW.distribution_share_id AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_partner_movements_del AFTER DELETE ON partner_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'partner_movements', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'partner_id', OLD.partner_id, 'kind', OLD.kind, 'amount', OLD.amount, 'movement_date', OLD.movement_date, 'note', OLD.note, 'distribution_share_id', OLD.distribution_share_id, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_period_closings_ins AFTER INSERT ON period_closings
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'period_closings', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'period_start', NEW.period_start, 'period_end', NEW.period_end, 'closed_at', NEW.closed_at, 'net_profit_at_closing', NEW.net_profit_at_closing, 'distributable_at_closing', NEW.distributable_at_closing, 'note', NEW.note, 'reopened_at', NEW.reopened_at, 'reopen_note', NEW.reopen_note, 'distribution_id', NEW.distribution_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_period_closings_upd AFTER UPDATE ON period_closings
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'period_closings', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'period_start' AS k, OLD.period_start AS o, NEW.period_start AS n
        UNION ALL SELECT 'period_end' AS k, OLD.period_end AS o, NEW.period_end AS n
        UNION ALL SELECT 'closed_at' AS k, OLD.closed_at AS o, NEW.closed_at AS n
        UNION ALL SELECT 'net_profit_at_closing' AS k, OLD.net_profit_at_closing AS o, NEW.net_profit_at_closing AS n
        UNION ALL SELECT 'distributable_at_closing' AS k, OLD.distributable_at_closing AS o, NEW.distributable_at_closing AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'reopened_at' AS k, OLD.reopened_at AS o, NEW.reopened_at AS n
        UNION ALL SELECT 'reopen_note' AS k, OLD.reopen_note AS o, NEW.reopen_note AS n
        UNION ALL SELECT 'distribution_id' AS k, OLD.distribution_id AS o, NEW.distribution_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_period_closings_del AFTER DELETE ON period_closings
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'period_closings', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'period_start', OLD.period_start, 'period_end', OLD.period_end, 'closed_at', OLD.closed_at, 'net_profit_at_closing', OLD.net_profit_at_closing, 'distributable_at_closing', OLD.distributable_at_closing, 'note', OLD.note, 'reopened_at', OLD.reopened_at, 'reopen_note', OLD.reopen_note, 'distribution_id', OLD.distribution_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_bank_balances_ins AFTER INSERT ON bank_balances
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'bank_balances', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'jalali_year', NEW.jalali_year, 'jalali_month', NEW.jalali_month, 'balance_day', NEW.balance_day, 'amount', NEW.amount, 'materials_value_at_cost', NEW.materials_value_at_cost, 'products_value_at_cost', NEW.products_value_at_cost, 'stock_valued_at', NEW.stock_valued_at, 'note', NEW.note, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_bank_balances_upd AFTER UPDATE ON bank_balances
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'bank_balances', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'jalali_year' AS k, OLD.jalali_year AS o, NEW.jalali_year AS n
        UNION ALL SELECT 'jalali_month' AS k, OLD.jalali_month AS o, NEW.jalali_month AS n
        UNION ALL SELECT 'balance_day' AS k, OLD.balance_day AS o, NEW.balance_day AS n
        UNION ALL SELECT 'amount' AS k, OLD.amount AS o, NEW.amount AS n
        UNION ALL SELECT 'materials_value_at_cost' AS k, OLD.materials_value_at_cost AS o, NEW.materials_value_at_cost AS n
        UNION ALL SELECT 'products_value_at_cost' AS k, OLD.products_value_at_cost AS o, NEW.products_value_at_cost AS n
        UNION ALL SELECT 'stock_valued_at' AS k, OLD.stock_valued_at AS o, NEW.stock_valued_at AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_bank_balances_del AFTER DELETE ON bank_balances
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'bank_balances', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'jalali_year', OLD.jalali_year, 'jalali_month', OLD.jalali_month, 'balance_day', OLD.balance_day, 'amount', OLD.amount, 'materials_value_at_cost', OLD.materials_value_at_cost, 'products_value_at_cost', OLD.products_value_at_cost, 'stock_valued_at', OLD.stock_valued_at, 'note', OLD.note, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
