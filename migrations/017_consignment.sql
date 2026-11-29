-- ============================================================
-- Consignment (docs/accounting-rules.md section 24)
--
-- The shop hands goods to a consignee, who sells them and pays later. Goods handed over leave the shelf with
-- SALE / PRODUCTION_CONSUMPTION movements that name the hand-over (stock_movements.reference_consignment_id) and have
-- no P&L effect. What is reported sold later becomes an order with channel CONSIGNMENT (revenue and COGS at the price
-- and cost frozen on the hand-over line, no stock movements of its own). Returns are RETURN movements. Consignee
-- payments are allocated to those orders oldest first, like supplier payments (section 21).
--
-- The CON counter (hand-over numbers) is not seeded here: db/consignments.py creates its row with the first
-- hand-over, so no existing table changes a row count in this migration.
--
-- Build 1 uses consignees, consignments, consignment_lines and consignment_returns; the sold-record side
-- (orders.channel CONSIGNMENT, order_items.consignment_line_id, consignee payments) is created here so that one
-- migration holds the whole schema; nothing writes to it before the build that needs it.
--
-- orders is rebuilt only to widen the channel CHECK and to add consignee_id, with SQLite's documented procedure
-- (create new, copy, drop old, rename, recreate indexes and triggers), exactly as migration 014 did. The migration
-- runner turns foreign keys off around this script (db/connection.py _apply_migration), so DROP TABLE does not
-- cascade into order_items or stock_movements.
--
-- Objects that reference orders (the same as 014; checked against a database built from 001-016):
--   - foreign keys order_items.order_id (ON DELETE CASCADE) and stock_movements.reference_order_id
--     (ON DELETE SET NULL) name the table, so they point at the rebuilt table after the rename.
--   - indexes idx_orders_date, idx_orders_status, idx_orders_channel, idx_orders_invoice_number_unique,
--     idx_orders_settlement_pending and ux_orders_replaces_order_id: dropped with the old table, recreated below
--     exactly as before.
--   - triggers trg_audit_orders_ins/upd/del: dropped with the old table, recreated below.
--
-- Every existing order row and value is copied unchanged, ids included, and the AUTOINCREMENT high-water mark is
-- carried over, so an id is never reused. consignee_id is NULL on every existing row. The copy runs before the audit
-- triggers exist, so it writes no audit rows (orders has no updated_at). There is no backfill.
-- ============================================================

-- ------------------------------------------------------------ consignees

CREATE TABLE consignees (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT NOT NULL CHECK (length(trim(name)) > 0),
    name_key             TEXT,
    default_discount_bps INTEGER NOT NULL DEFAULT 0 CHECK (default_discount_bps BETWEEN 0 AND 10000),
    phone                TEXT,
    notes                TEXT,
    is_active            INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT
);

CREATE UNIQUE INDEX ux_consignees_name_key ON consignees(name_key) WHERE name_key IS NOT NULL;

CREATE TRIGGER trg_consignees_updated_at
AFTER UPDATE OF id, name, default_discount_bps, phone, notes, is_active, created_at ON consignees
BEGIN
    UPDATE consignees SET updated_at = datetime('now') WHERE id = NEW.id;
END;

-- ------------------------------------------------------------ orders rebuild (channel CONSIGNMENT, consignee_id)

CREATE TEMP TABLE m017_sequence AS
    SELECT seq FROM sqlite_sequence WHERE name = 'orders';

CREATE TABLE orders_new (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number           TEXT,
    order_date               TEXT NOT NULL DEFAULT (datetime('now')),
    status                   TEXT NOT NULL CHECK (status IN (
                                 'DRAFT', 'PENDING', 'PAID', 'COMPLETED', 'CANCELLED', 'REFUNDED', 'VOIDED'
                             )),
    channel                  TEXT NOT NULL CHECK (channel IN (
                                 'INSTAGRAM', 'WEBSITE', 'WHOLESALE', 'IN_PERSON', 'OTHER', 'CONSIGNMENT'
                             )),
    customer_name            TEXT,
    shipping_charge          INTEGER NOT NULL DEFAULT 0 CHECK (shipping_charge >= 0),
    postage_cost             INTEGER NOT NULL DEFAULT 0 CHECK (postage_cost >= 0),
    transaction_fee          INTEGER NOT NULL DEFAULT 0 CHECK (transaction_fee >= 0),
    notes                    TEXT,
    packaging_kit_id         INTEGER REFERENCES packaging_kits(id),
    packaging_cost           INTEGER NOT NULL DEFAULT 0 CHECK (packaging_cost >= 0),
    stock_committed          INTEGER NOT NULL DEFAULT 1 CHECK (stock_committed IN (0, 1)),
    payment_method_id        INTEGER REFERENCES payment_methods(id),
    payment_reference        TEXT,
    paid_date                TEXT,
    expected_settlement_date TEXT,
    paid_jalali_year         INTEGER,
    paid_jalali_month        INTEGER,
    settlement_id            INTEGER REFERENCES settlements(id),
    void_reason              TEXT,
    voided_at                TEXT,
    replaces_order_id        INTEGER REFERENCES orders(id),
    consignee_id             INTEGER REFERENCES consignees(id),
    CHECK ((status = 'VOIDED') = (voided_at IS NOT NULL)),
    CHECK (status <> 'VOIDED' OR length(trim(coalesce(void_reason, ''))) > 0),
    CHECK (replaces_order_id IS NULL OR replaces_order_id <> id),
    -- a consignment sale is the consignee's, and only a consignment sale has a consignee
    CHECK ((channel = 'CONSIGNMENT') = (consignee_id IS NOT NULL)),
    -- a consignment sale has no payment method, fee, shipping, postage, kit or settlement, and is never paid or
    -- completed by a status change: what the consignee has paid is derived from the consignee payments
    CHECK (channel <> 'CONSIGNMENT' OR (
        status IN ('PENDING', 'VOIDED') AND payment_method_id IS NULL AND transaction_fee = 0
        AND shipping_charge = 0 AND postage_cost = 0 AND packaging_kit_id IS NULL
        AND packaging_cost = 0 AND settlement_id IS NULL AND paid_date IS NULL
    ))
);

INSERT INTO orders_new (
    id, invoice_number, order_date, status, channel, customer_name,
    shipping_charge, postage_cost, transaction_fee, notes,
    packaging_kit_id, packaging_cost, stock_committed,
    payment_method_id, payment_reference, paid_date, expected_settlement_date,
    paid_jalali_year, paid_jalali_month, settlement_id,
    void_reason, voided_at, replaces_order_id
)
SELECT
    id, invoice_number, order_date, status, channel, customer_name,
    shipping_charge, postage_cost, transaction_fee, notes,
    packaging_kit_id, packaging_cost, stock_committed,
    payment_method_id, payment_reference, paid_date, expected_settlement_date,
    paid_jalali_year, paid_jalali_month, settlement_id,
    void_reason, voided_at, replaces_order_id
FROM orders;

DROP TABLE orders;

ALTER TABLE orders_new RENAME TO orders;

DELETE FROM sqlite_sequence WHERE name = 'orders';
INSERT INTO sqlite_sequence (name, seq)
    SELECT 'orders', MAX(seq) FROM (
        SELECT seq FROM temp.m017_sequence
        UNION ALL SELECT MAX(id) FROM orders
    )
    HAVING MAX(seq) IS NOT NULL;
DROP TABLE temp.m017_sequence;

CREATE INDEX idx_orders_date                       ON orders(order_date);
CREATE INDEX idx_orders_status                     ON orders(status);
CREATE INDEX idx_orders_channel                     ON orders(channel);
CREATE UNIQUE INDEX idx_orders_invoice_number_unique
    ON orders(invoice_number) WHERE invoice_number IS NOT NULL;
CREATE INDEX idx_orders_settlement_pending ON orders(payment_method_id, settlement_id);
CREATE UNIQUE INDEX ux_orders_replaces_order_id
    ON orders(replaces_order_id) WHERE replaces_order_id IS NOT NULL;
CREATE INDEX idx_orders_consignee ON orders(consignee_id) WHERE consignee_id IS NOT NULL;

-- ------------------------------------------------------------ consignments (hand-overs) and their lines

CREATE TABLE consignments (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    consignment_number TEXT NOT NULL,
    consignee_id       INTEGER NOT NULL REFERENCES consignees(id),
    handover_date      TEXT NOT NULL DEFAULT (datetime('now')),
    discount_bps       INTEGER NOT NULL CHECK (discount_bps BETWEEN 0 AND 10000),
    notes              TEXT,
    status             TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CANCELLED')),
    cancel_reason      TEXT,
    cancelled_at       TEXT,
    from_order_id      INTEGER REFERENCES orders(id),
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK ((status = 'CANCELLED') = (cancelled_at IS NOT NULL)),
    CHECK (status <> 'CANCELLED' OR length(trim(coalesce(cancel_reason, ''))) > 0)
);

CREATE UNIQUE INDEX ux_consignments_number ON consignments(consignment_number);
CREATE INDEX idx_consignments_consignee ON consignments(consignee_id, handover_date);
CREATE UNIQUE INDEX ux_consignments_from_order ON consignments(from_order_id) WHERE from_order_id IS NOT NULL;

CREATE TABLE consignment_lines (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    consignment_id  INTEGER NOT NULL REFERENCES consignments(id),
    product_id      INTEGER NOT NULL REFERENCES products(id),
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    list_unit_price INTEGER NOT NULL CHECK (list_unit_price >= 0),
    unit_price      INTEGER NOT NULL CHECK (unit_price >= 0),
    unit_cost       INTEGER NOT NULL CHECK (unit_cost >= 0),
    made_quantity   INTEGER NOT NULL DEFAULT 0 CHECK (made_quantity BETWEEN 0 AND quantity),
    UNIQUE (consignment_id, product_id)
);

CREATE INDEX idx_consignment_lines_product ON consignment_lines(product_id);

-- ------------------------------------------------------------ links on existing tables
-- The old audit triggers of both tables are replaced below by triggers that also log the new column.

DROP TRIGGER trg_audit_order_items_ins;
DROP TRIGGER trg_audit_order_items_upd;
DROP TRIGGER trg_audit_order_items_del;
DROP TRIGGER trg_audit_stock_movements_ins;
DROP TRIGGER trg_audit_stock_movements_upd;
DROP TRIGGER trg_audit_stock_movements_del;

ALTER TABLE order_items ADD COLUMN consignment_line_id INTEGER REFERENCES consignment_lines(id);
CREATE INDEX idx_order_items_consignment_line ON order_items(consignment_line_id)
    WHERE consignment_line_id IS NOT NULL;

ALTER TABLE stock_movements ADD COLUMN reference_consignment_id INTEGER REFERENCES consignments(id);
CREATE INDEX idx_stock_movements_consignment ON stock_movements(reference_consignment_id)
    WHERE reference_consignment_id IS NOT NULL;

-- ------------------------------------------------------------ returns to stock

CREATE TABLE consignment_returns (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    consignment_line_id INTEGER NOT NULL REFERENCES consignment_lines(id),
    return_date         TEXT NOT NULL,
    quantity            INTEGER NOT NULL CHECK (quantity > 0),
    stock_movement_id   INTEGER NOT NULL UNIQUE REFERENCES stock_movements(id),
    notes               TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_consignment_returns_line ON consignment_returns(consignment_line_id);

-- ------------------------------------------------------------ consignee payments (money received)

CREATE TABLE consignee_payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    consignee_id INTEGER NOT NULL REFERENCES consignees(id),
    payment_date TEXT NOT NULL,
    amount       INTEGER NOT NULL CHECK (amount > 0),
    method       TEXT NOT NULL CHECK (method IN ('CASH', 'CARD', 'BANK_TRANSFER', 'CHEQUE', 'OTHER')),
    reference    TEXT,
    note         TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT
);

CREATE TABLE consignee_payment_allocations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id INTEGER NOT NULL REFERENCES consignee_payments(id) ON DELETE CASCADE,
    order_id   INTEGER NOT NULL REFERENCES orders(id),
    amount     INTEGER NOT NULL CHECK (amount > 0),
    UNIQUE (payment_id, order_id)
);

CREATE TRIGGER trg_consignee_payments_updated_at
AFTER UPDATE OF id, consignee_id, payment_date, amount, method, reference, note, created_at ON consignee_payments
BEGIN
    UPDATE consignee_payments SET updated_at = datetime('now') WHERE id = NEW.id;
END;

CREATE INDEX idx_consignee_payments_consignee_date ON consignee_payments(consignee_id, payment_date);
CREATE INDEX idx_consignee_payment_allocations_payment ON consignee_payment_allocations(payment_id);
CREATE INDEX idx_consignee_payment_allocations_order ON consignee_payment_allocations(order_id);

-- ------------------------------------------------------------ audit triggers
-- db/audit.py audit_trigger_sql output for every new table and for the three rebuilt or altered ones
-- (orders, order_items, stock_movements), generated against the schema above.
-- consignees
CREATE TRIGGER trg_audit_consignees_ins AFTER INSERT ON consignees
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignees', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'name', NEW.name, 'default_discount_bps', NEW.default_discount_bps, 'phone', NEW.phone, 'notes', NEW.notes, 'is_active', NEW.is_active, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignees_upd AFTER UPDATE ON consignees
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignees', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'name' AS k, OLD.name AS o, NEW.name AS n
        UNION ALL SELECT 'default_discount_bps' AS k, OLD.default_discount_bps AS o, NEW.default_discount_bps AS n
        UNION ALL SELECT 'phone' AS k, OLD.phone AS o, NEW.phone AS n
        UNION ALL SELECT 'notes' AS k, OLD.notes AS o, NEW.notes AS n
        UNION ALL SELECT 'is_active' AS k, OLD.is_active AS o, NEW.is_active AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignees_del AFTER DELETE ON consignees
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignees', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'name', OLD.name, 'default_discount_bps', OLD.default_discount_bps, 'phone', OLD.phone, 'notes', OLD.notes, 'is_active', OLD.is_active, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- consignments
CREATE TRIGGER trg_audit_consignments_ins AFTER INSERT ON consignments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignments', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'consignment_number', NEW.consignment_number, 'consignee_id', NEW.consignee_id, 'handover_date', NEW.handover_date, 'discount_bps', NEW.discount_bps, 'notes', NEW.notes, 'status', NEW.status, 'cancel_reason', NEW.cancel_reason, 'cancelled_at', NEW.cancelled_at, 'from_order_id', NEW.from_order_id, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignments_upd AFTER UPDATE ON consignments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignments', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'consignment_number' AS k, OLD.consignment_number AS o, NEW.consignment_number AS n
        UNION ALL SELECT 'consignee_id' AS k, OLD.consignee_id AS o, NEW.consignee_id AS n
        UNION ALL SELECT 'handover_date' AS k, OLD.handover_date AS o, NEW.handover_date AS n
        UNION ALL SELECT 'discount_bps' AS k, OLD.discount_bps AS o, NEW.discount_bps AS n
        UNION ALL SELECT 'notes' AS k, OLD.notes AS o, NEW.notes AS n
        UNION ALL SELECT 'status' AS k, OLD.status AS o, NEW.status AS n
        UNION ALL SELECT 'cancel_reason' AS k, OLD.cancel_reason AS o, NEW.cancel_reason AS n
        UNION ALL SELECT 'cancelled_at' AS k, OLD.cancelled_at AS o, NEW.cancelled_at AS n
        UNION ALL SELECT 'from_order_id' AS k, OLD.from_order_id AS o, NEW.from_order_id AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignments_del AFTER DELETE ON consignments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignments', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'consignment_number', OLD.consignment_number, 'consignee_id', OLD.consignee_id, 'handover_date', OLD.handover_date, 'discount_bps', OLD.discount_bps, 'notes', OLD.notes, 'status', OLD.status, 'cancel_reason', OLD.cancel_reason, 'cancelled_at', OLD.cancelled_at, 'from_order_id', OLD.from_order_id, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- consignment_lines
CREATE TRIGGER trg_audit_consignment_lines_ins AFTER INSERT ON consignment_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignment_lines', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'consignment_id', NEW.consignment_id, 'product_id', NEW.product_id, 'quantity', NEW.quantity, 'list_unit_price', NEW.list_unit_price, 'unit_price', NEW.unit_price, 'unit_cost', NEW.unit_cost, 'made_quantity', NEW.made_quantity), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignment_lines_upd AFTER UPDATE ON consignment_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignment_lines', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'consignment_id' AS k, OLD.consignment_id AS o, NEW.consignment_id AS n
        UNION ALL SELECT 'product_id' AS k, OLD.product_id AS o, NEW.product_id AS n
        UNION ALL SELECT 'quantity' AS k, OLD.quantity AS o, NEW.quantity AS n
        UNION ALL SELECT 'list_unit_price' AS k, OLD.list_unit_price AS o, NEW.list_unit_price AS n
        UNION ALL SELECT 'unit_price' AS k, OLD.unit_price AS o, NEW.unit_price AS n
        UNION ALL SELECT 'unit_cost' AS k, OLD.unit_cost AS o, NEW.unit_cost AS n
        UNION ALL SELECT 'made_quantity' AS k, OLD.made_quantity AS o, NEW.made_quantity AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignment_lines_del AFTER DELETE ON consignment_lines
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignment_lines', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'consignment_id', OLD.consignment_id, 'product_id', OLD.product_id, 'quantity', OLD.quantity, 'list_unit_price', OLD.list_unit_price, 'unit_price', OLD.unit_price, 'unit_cost', OLD.unit_cost, 'made_quantity', OLD.made_quantity), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- consignment_returns
CREATE TRIGGER trg_audit_consignment_returns_ins AFTER INSERT ON consignment_returns
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignment_returns', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'consignment_line_id', NEW.consignment_line_id, 'return_date', NEW.return_date, 'quantity', NEW.quantity, 'stock_movement_id', NEW.stock_movement_id, 'notes', NEW.notes, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignment_returns_upd AFTER UPDATE ON consignment_returns
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignment_returns', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'consignment_line_id' AS k, OLD.consignment_line_id AS o, NEW.consignment_line_id AS n
        UNION ALL SELECT 'return_date' AS k, OLD.return_date AS o, NEW.return_date AS n
        UNION ALL SELECT 'quantity' AS k, OLD.quantity AS o, NEW.quantity AS n
        UNION ALL SELECT 'stock_movement_id' AS k, OLD.stock_movement_id AS o, NEW.stock_movement_id AS n
        UNION ALL SELECT 'notes' AS k, OLD.notes AS o, NEW.notes AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignment_returns_del AFTER DELETE ON consignment_returns
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignment_returns', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'consignment_line_id', OLD.consignment_line_id, 'return_date', OLD.return_date, 'quantity', OLD.quantity, 'stock_movement_id', OLD.stock_movement_id, 'notes', OLD.notes, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- consignee_payments
CREATE TRIGGER trg_audit_consignee_payments_ins AFTER INSERT ON consignee_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignee_payments', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'consignee_id', NEW.consignee_id, 'payment_date', NEW.payment_date, 'amount', NEW.amount, 'method', NEW.method, 'reference', NEW.reference, 'note', NEW.note, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignee_payments_upd AFTER UPDATE ON consignee_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignee_payments', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'consignee_id' AS k, OLD.consignee_id AS o, NEW.consignee_id AS n
        UNION ALL SELECT 'payment_date' AS k, OLD.payment_date AS o, NEW.payment_date AS n
        UNION ALL SELECT 'amount' AS k, OLD.amount AS o, NEW.amount AS n
        UNION ALL SELECT 'method' AS k, OLD.method AS o, NEW.method AS n
        UNION ALL SELECT 'reference' AS k, OLD.reference AS o, NEW.reference AS n
        UNION ALL SELECT 'note' AS k, OLD.note AS o, NEW.note AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignee_payments_del AFTER DELETE ON consignee_payments
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignee_payments', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'consignee_id', OLD.consignee_id, 'payment_date', OLD.payment_date, 'amount', OLD.amount, 'method', OLD.method, 'reference', OLD.reference, 'note', OLD.note, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- consignee_payment_allocations
CREATE TRIGGER trg_audit_consignee_payment_allocations_ins AFTER INSERT ON consignee_payment_allocations
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'consignee_payment_allocations', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'payment_id', NEW.payment_id, 'order_id', NEW.order_id, 'amount', NEW.amount), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_consignee_payment_allocations_upd AFTER UPDATE ON consignee_payment_allocations
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'consignee_payment_allocations', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'payment_id' AS k, OLD.payment_id AS o, NEW.payment_id AS n
        UNION ALL SELECT 'order_id' AS k, OLD.order_id AS o, NEW.order_id AS n
        UNION ALL SELECT 'amount' AS k, OLD.amount AS o, NEW.amount AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_consignee_payment_allocations_del AFTER DELETE ON consignee_payment_allocations
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'consignee_payment_allocations', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'payment_id', OLD.payment_id, 'order_id', OLD.order_id, 'amount', OLD.amount), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- orders
CREATE TRIGGER trg_audit_orders_ins AFTER INSERT ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'orders', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'invoice_number', NEW.invoice_number, 'order_date', NEW.order_date, 'status', NEW.status, 'channel', NEW.channel, 'customer_name', NEW.customer_name, 'shipping_charge', NEW.shipping_charge, 'postage_cost', NEW.postage_cost, 'transaction_fee', NEW.transaction_fee, 'notes', NEW.notes, 'packaging_kit_id', NEW.packaging_kit_id, 'packaging_cost', NEW.packaging_cost, 'stock_committed', NEW.stock_committed, 'payment_method_id', NEW.payment_method_id, 'payment_reference', NEW.payment_reference, 'paid_date', NEW.paid_date, 'expected_settlement_date', NEW.expected_settlement_date, 'paid_jalali_year', NEW.paid_jalali_year, 'paid_jalali_month', NEW.paid_jalali_month, 'settlement_id', NEW.settlement_id, 'void_reason', NEW.void_reason, 'voided_at', NEW.voided_at, 'replaces_order_id', NEW.replaces_order_id, 'consignee_id', NEW.consignee_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_orders_upd AFTER UPDATE ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'orders', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'invoice_number' AS k, OLD.invoice_number AS o, NEW.invoice_number AS n
        UNION ALL SELECT 'order_date' AS k, OLD.order_date AS o, NEW.order_date AS n
        UNION ALL SELECT 'status' AS k, OLD.status AS o, NEW.status AS n
        UNION ALL SELECT 'channel' AS k, OLD.channel AS o, NEW.channel AS n
        UNION ALL SELECT 'customer_name' AS k, OLD.customer_name AS o, NEW.customer_name AS n
        UNION ALL SELECT 'shipping_charge' AS k, OLD.shipping_charge AS o, NEW.shipping_charge AS n
        UNION ALL SELECT 'postage_cost' AS k, OLD.postage_cost AS o, NEW.postage_cost AS n
        UNION ALL SELECT 'transaction_fee' AS k, OLD.transaction_fee AS o, NEW.transaction_fee AS n
        UNION ALL SELECT 'notes' AS k, OLD.notes AS o, NEW.notes AS n
        UNION ALL SELECT 'packaging_kit_id' AS k, OLD.packaging_kit_id AS o, NEW.packaging_kit_id AS n
        UNION ALL SELECT 'packaging_cost' AS k, OLD.packaging_cost AS o, NEW.packaging_cost AS n
        UNION ALL SELECT 'stock_committed' AS k, OLD.stock_committed AS o, NEW.stock_committed AS n
        UNION ALL SELECT 'payment_method_id' AS k, OLD.payment_method_id AS o, NEW.payment_method_id AS n
        UNION ALL SELECT 'payment_reference' AS k, OLD.payment_reference AS o, NEW.payment_reference AS n
        UNION ALL SELECT 'paid_date' AS k, OLD.paid_date AS o, NEW.paid_date AS n
        UNION ALL SELECT 'expected_settlement_date' AS k, OLD.expected_settlement_date AS o, NEW.expected_settlement_date AS n
        UNION ALL SELECT 'paid_jalali_year' AS k, OLD.paid_jalali_year AS o, NEW.paid_jalali_year AS n
        UNION ALL SELECT 'paid_jalali_month' AS k, OLD.paid_jalali_month AS o, NEW.paid_jalali_month AS n
        UNION ALL SELECT 'settlement_id' AS k, OLD.settlement_id AS o, NEW.settlement_id AS n
        UNION ALL SELECT 'void_reason' AS k, OLD.void_reason AS o, NEW.void_reason AS n
        UNION ALL SELECT 'voided_at' AS k, OLD.voided_at AS o, NEW.voided_at AS n
        UNION ALL SELECT 'replaces_order_id' AS k, OLD.replaces_order_id AS o, NEW.replaces_order_id AS n
        UNION ALL SELECT 'consignee_id' AS k, OLD.consignee_id AS o, NEW.consignee_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_orders_del AFTER DELETE ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'orders', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'invoice_number', OLD.invoice_number, 'order_date', OLD.order_date, 'status', OLD.status, 'channel', OLD.channel, 'customer_name', OLD.customer_name, 'shipping_charge', OLD.shipping_charge, 'postage_cost', OLD.postage_cost, 'transaction_fee', OLD.transaction_fee, 'notes', OLD.notes, 'packaging_kit_id', OLD.packaging_kit_id, 'packaging_cost', OLD.packaging_cost, 'stock_committed', OLD.stock_committed, 'payment_method_id', OLD.payment_method_id, 'payment_reference', OLD.payment_reference, 'paid_date', OLD.paid_date, 'expected_settlement_date', OLD.expected_settlement_date, 'paid_jalali_year', OLD.paid_jalali_year, 'paid_jalali_month', OLD.paid_jalali_month, 'settlement_id', OLD.settlement_id, 'void_reason', OLD.void_reason, 'voided_at', OLD.voided_at, 'replaces_order_id', OLD.replaces_order_id, 'consignee_id', OLD.consignee_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- order_items
CREATE TRIGGER trg_audit_order_items_ins AFTER INSERT ON order_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'order_items', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'order_id', NEW.order_id, 'product_id', NEW.product_id, 'quantity', NEW.quantity, 'list_price', NEW.list_price, 'discount_amount', NEW.discount_amount, 'discount_reason', NEW.discount_reason, 'unit_price', NEW.unit_price, 'unit_cost_at_time', NEW.unit_cost_at_time, 'consignment_line_id', NEW.consignment_line_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_order_items_upd AFTER UPDATE ON order_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'order_items', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'order_id' AS k, OLD.order_id AS o, NEW.order_id AS n
        UNION ALL SELECT 'product_id' AS k, OLD.product_id AS o, NEW.product_id AS n
        UNION ALL SELECT 'quantity' AS k, OLD.quantity AS o, NEW.quantity AS n
        UNION ALL SELECT 'list_price' AS k, OLD.list_price AS o, NEW.list_price AS n
        UNION ALL SELECT 'discount_amount' AS k, OLD.discount_amount AS o, NEW.discount_amount AS n
        UNION ALL SELECT 'discount_reason' AS k, OLD.discount_reason AS o, NEW.discount_reason AS n
        UNION ALL SELECT 'unit_price' AS k, OLD.unit_price AS o, NEW.unit_price AS n
        UNION ALL SELECT 'unit_cost_at_time' AS k, OLD.unit_cost_at_time AS o, NEW.unit_cost_at_time AS n
        UNION ALL SELECT 'consignment_line_id' AS k, OLD.consignment_line_id AS o, NEW.consignment_line_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_order_items_del AFTER DELETE ON order_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'order_items', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'order_id', OLD.order_id, 'product_id', OLD.product_id, 'quantity', OLD.quantity, 'list_price', OLD.list_price, 'discount_amount', OLD.discount_amount, 'discount_reason', OLD.discount_reason, 'unit_price', OLD.unit_price, 'unit_cost_at_time', OLD.unit_cost_at_time, 'consignment_line_id', OLD.consignment_line_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- stock_movements
CREATE TRIGGER trg_audit_stock_movements_ins AFTER INSERT ON stock_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'stock_movements', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'item_type', NEW.item_type, 'item_id', NEW.item_id, 'quantity_change', NEW.quantity_change, 'reason', NEW.reason, 'reference_order_id', NEW.reference_order_id, 'reference_production_batch_id', NEW.reference_production_batch_id, 'movement_date', NEW.movement_date, 'notes', NEW.notes, 'unit_cost_at_time', NEW.unit_cost_at_time, 'reference_consignment_id', NEW.reference_consignment_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_stock_movements_upd AFTER UPDATE ON stock_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'stock_movements', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'item_type' AS k, OLD.item_type AS o, NEW.item_type AS n
        UNION ALL SELECT 'item_id' AS k, OLD.item_id AS o, NEW.item_id AS n
        UNION ALL SELECT 'quantity_change' AS k, OLD.quantity_change AS o, NEW.quantity_change AS n
        UNION ALL SELECT 'reason' AS k, OLD.reason AS o, NEW.reason AS n
        UNION ALL SELECT 'reference_order_id' AS k, OLD.reference_order_id AS o, NEW.reference_order_id AS n
        UNION ALL SELECT 'reference_production_batch_id' AS k, OLD.reference_production_batch_id AS o, NEW.reference_production_batch_id AS n
        UNION ALL SELECT 'movement_date' AS k, OLD.movement_date AS o, NEW.movement_date AS n
        UNION ALL SELECT 'notes' AS k, OLD.notes AS o, NEW.notes AS n
        UNION ALL SELECT 'unit_cost_at_time' AS k, OLD.unit_cost_at_time AS o, NEW.unit_cost_at_time AS n
        UNION ALL SELECT 'reference_consignment_id' AS k, OLD.reference_consignment_id AS o, NEW.reference_consignment_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_stock_movements_del AFTER DELETE ON stock_movements
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'stock_movements', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'item_type', OLD.item_type, 'item_id', OLD.item_id, 'quantity_change', OLD.quantity_change, 'reason', OLD.reason, 'reference_order_id', OLD.reference_order_id, 'reference_production_batch_id', OLD.reference_production_batch_id, 'movement_date', OLD.movement_date, 'notes', OLD.notes, 'unit_cost_at_time', OLD.unit_cost_at_time, 'reference_consignment_id', OLD.reference_consignment_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

