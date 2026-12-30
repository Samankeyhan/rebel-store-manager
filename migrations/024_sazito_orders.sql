-- ============================================================
-- Orders of the web shop («سفارش‌های سازیتو»), docs/accounting-rules.md section 29
--
-- sazito_orders: the inbox. One row per Sazito order, keyed by Sazito's own id, so receiving the same order again only refreshes
-- it. Nothing here is a sale: a «مدیر» confirms a row, and the normal order code writes the order (order_id). snapshot is
-- the part of Sazito's answer the shop needs, amounts already in Rial (JSON, db/sazito_snapshot.py); it never holds an address,
-- an email, a place on the map or Sazito's order_identifier. fingerprint covers what matters for the sale; decided_* is the
-- version the manager last dealt with, so a later change on Sazito shows as fingerprint <> decided_fingerprint.
-- announced_at: when the webhook named the order (NULL = only the scheduled read found it).
-- sazito_variants / sazito_discount_codes / sazito_payment_types: what a Sazito product, code or gateway is here; NULL = not said yet.
-- sazito_link: one row: from which moment orders are taken (NULL = none are), the reason of a customer's credit, and how the connection is
-- doing. sale_suggestion_id is only the reason the card offers with one click for a sale price; it is never used by itself: the manager
-- names the reason of a sale price on every order.
-- orders gets the customer's phone, city and province and the Sazito number (one live order per number; a voided one frees it).
--
-- No existing row changes and nothing is logged: the new columns are empty and the rows added here come before the triggers.
-- The gateways, the codes and the two reasons are found by name; on a database without those names they stay NULL.
-- ============================================================

DROP TRIGGER trg_audit_orders_ins;
DROP TRIGGER trg_audit_orders_upd;
DROP TRIGGER trg_audit_orders_del;

ALTER TABLE orders ADD COLUMN customer_phone TEXT;
ALTER TABLE orders ADD COLUMN customer_city TEXT;
ALTER TABLE orders ADD COLUMN customer_province TEXT;
ALTER TABLE orders ADD COLUMN sazito_order_number TEXT
    CHECK (sazito_order_number IS NULL OR (length(sazito_order_number) > 0 AND channel = 'WEBSITE'));
CREATE UNIQUE INDEX ux_orders_sazito_order_number
    ON orders(sazito_order_number) WHERE sazito_order_number IS NOT NULL AND status <> 'VOIDED';

CREATE TABLE sazito_orders (
    sazito_id           INTEGER PRIMARY KEY CHECK (sazito_id > 0),
    order_number        TEXT NOT NULL UNIQUE,
    placed_at           TEXT NOT NULL,
    sazito_status       TEXT NOT NULL,
    snapshot            TEXT NOT NULL,
    fingerprint         TEXT NOT NULL,
    state               TEXT NOT NULL DEFAULT 'NEW' CHECK (state IN ('NEW', 'CONFIRMED', 'IGNORED')),
    order_id            INTEGER UNIQUE REFERENCES orders(id),
    is_linked           INTEGER NOT NULL DEFAULT 0 CHECK (is_linked IN (0, 1)),
    ignore_reason       TEXT,
    decided_snapshot    TEXT,
    decided_fingerprint TEXT,
    decided_by          TEXT,
    decided_at          TEXT,
    announced_at        TEXT,
    received_at         TEXT NOT NULL,
    refreshed_at        TEXT NOT NULL,
    CHECK ((state = 'CONFIRMED') = (order_id IS NOT NULL)),
    CHECK ((state = 'IGNORED') = (ignore_reason IS NOT NULL)),
    CHECK (is_linked = 0 OR order_id IS NOT NULL),
    CHECK ((state = 'NEW') = (decided_fingerprint IS NULL) AND (state = 'NEW') = (decided_snapshot IS NULL)
           AND (state = 'NEW') = (decided_at IS NULL))
);
CREATE INDEX idx_sazito_orders_state ON sazito_orders(state, placed_at);

CREATE TABLE sazito_variants (
    variant_id        INTEGER PRIMARY KEY CHECK (variant_id > 0),
    sazito_product_id INTEGER,
    sku               TEXT,
    title             TEXT NOT NULL,
    product_id        INTEGER REFERENCES products(id)
);
CREATE INDEX idx_sazito_variants_product ON sazito_variants(product_id);

CREATE TABLE sazito_discount_codes (
    code      TEXT PRIMARY KEY COLLATE NOCASE CHECK (length(code) > 0),
    reason_id INTEGER REFERENCES discount_reasons(id)
);

CREATE TABLE sazito_payment_types (
    code              TEXT PRIMARY KEY CHECK (length(code) > 0),
    title             TEXT,
    payment_method_id INTEGER REFERENCES payment_methods(id)
);

CREATE TABLE sazito_link (
    id                 INTEGER PRIMARY KEY CHECK (id = 1),
    import_from        TEXT,
    credit_reason_id   INTEGER REFERENCES discount_reasons(id),
    sale_suggestion_id INTEGER REFERENCES discount_reasons(id),
    last_webhook_at    TEXT,
    last_read_at       TEXT,
    last_error_at      TEXT,
    last_error         TEXT
);

INSERT INTO sazito_link (id, credit_reason_id, sale_suggestion_id) VALUES (
    1,
    (SELECT id FROM discount_reasons WHERE name = 'اعتبار' OR name LIKE 'اعتبار (%' ORDER BY id LIMIT 1),
    (SELECT id FROM discount_reasons WHERE name = 'بلک فرایدی' OR name LIKE 'بلک فرایدی (%' ORDER BY id LIMIT 1)
);
-- First1 is the spare code sent when First does not work. test was used once: the manager decides if it ever comes back.
INSERT INTO sazito_discount_codes (code, reason_id) VALUES
    ('First', (SELECT id FROM discount_reasons WHERE name = 'خرید اول' OR name LIKE 'خرید اول (%' ORDER BY id LIMIT 1)),
    ('First1', (SELECT id FROM discount_reasons WHERE name = 'خرید اول' OR name LIKE 'خرید اول (%' ORDER BY id LIMIT 1)),
    ('test', NULL);
INSERT INTO sazito_payment_types (code, title, payment_method_id) VALUES
    ('zarinpalpayment', 'درگاه پرداخت زرین پال', (SELECT id FROM payment_methods WHERE name = 'زرین پال')),
    ('digipaypayment', 'درگاه پرداخت دیجی‌پی', (SELECT id FROM payment_methods WHERE name = 'دیجی پی')),
    ('cardtocardpayment', 'پرداخت کارت به کارت', (SELECT id FROM payment_methods WHERE name = 'کارت به کارت'));

-- orders
CREATE TRIGGER trg_audit_orders_ins AFTER INSERT ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'orders', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'invoice_number', NEW.invoice_number, 'order_date', NEW.order_date, 'status', NEW.status, 'channel', NEW.channel, 'customer_name', NEW.customer_name, 'shipping_charge', NEW.shipping_charge, 'postage_cost', NEW.postage_cost, 'transaction_fee', NEW.transaction_fee, 'notes', NEW.notes, 'packaging_kit_id', NEW.packaging_kit_id, 'packaging_cost', NEW.packaging_cost, 'stock_committed', NEW.stock_committed, 'payment_method_id', NEW.payment_method_id, 'payment_reference', NEW.payment_reference, 'paid_date', NEW.paid_date, 'expected_settlement_date', NEW.expected_settlement_date, 'paid_jalali_year', NEW.paid_jalali_year, 'paid_jalali_month', NEW.paid_jalali_month, 'settlement_id', NEW.settlement_id, 'void_reason', NEW.void_reason, 'voided_at', NEW.voided_at, 'replaces_order_id', NEW.replaces_order_id, 'consignee_id', NEW.consignee_id, 'ordered_at', NEW.ordered_at, 'order_discount_amount', NEW.order_discount_amount, 'order_discount_bps', NEW.order_discount_bps, 'order_discount_reason_id', NEW.order_discount_reason_id, 'order_discount_reason', NEW.order_discount_reason, 'customer_phone', NEW.customer_phone, 'customer_city', NEW.customer_city, 'customer_province', NEW.customer_province, 'sazito_order_number', NEW.sazito_order_number), c.actor, c.op_id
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
        UNION ALL SELECT 'ordered_at' AS k, OLD.ordered_at AS o, NEW.ordered_at AS n
        UNION ALL SELECT 'order_discount_amount' AS k, OLD.order_discount_amount AS o, NEW.order_discount_amount AS n
        UNION ALL SELECT 'order_discount_bps' AS k, OLD.order_discount_bps AS o, NEW.order_discount_bps AS n
        UNION ALL SELECT 'order_discount_reason_id' AS k, OLD.order_discount_reason_id AS o, NEW.order_discount_reason_id AS n
        UNION ALL SELECT 'order_discount_reason' AS k, OLD.order_discount_reason AS o, NEW.order_discount_reason AS n
        UNION ALL SELECT 'customer_phone' AS k, OLD.customer_phone AS o, NEW.customer_phone AS n
        UNION ALL SELECT 'customer_city' AS k, OLD.customer_city AS o, NEW.customer_city AS n
        UNION ALL SELECT 'customer_province' AS k, OLD.customer_province AS o, NEW.customer_province AS n
        UNION ALL SELECT 'sazito_order_number' AS k, OLD.sazito_order_number AS o, NEW.sazito_order_number AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_orders_del AFTER DELETE ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'orders', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'invoice_number', OLD.invoice_number, 'order_date', OLD.order_date, 'status', OLD.status, 'channel', OLD.channel, 'customer_name', OLD.customer_name, 'shipping_charge', OLD.shipping_charge, 'postage_cost', OLD.postage_cost, 'transaction_fee', OLD.transaction_fee, 'notes', OLD.notes, 'packaging_kit_id', OLD.packaging_kit_id, 'packaging_cost', OLD.packaging_cost, 'stock_committed', OLD.stock_committed, 'payment_method_id', OLD.payment_method_id, 'payment_reference', OLD.payment_reference, 'paid_date', OLD.paid_date, 'expected_settlement_date', OLD.expected_settlement_date, 'paid_jalali_year', OLD.paid_jalali_year, 'paid_jalali_month', OLD.paid_jalali_month, 'settlement_id', OLD.settlement_id, 'void_reason', OLD.void_reason, 'voided_at', OLD.voided_at, 'replaces_order_id', OLD.replaces_order_id, 'consignee_id', OLD.consignee_id, 'ordered_at', OLD.ordered_at, 'order_discount_amount', OLD.order_discount_amount, 'order_discount_bps', OLD.order_discount_bps, 'order_discount_reason_id', OLD.order_discount_reason_id, 'order_discount_reason', OLD.order_discount_reason, 'customer_phone', OLD.customer_phone, 'customer_city', OLD.customer_city, 'customer_province', OLD.customer_province, 'sazito_order_number', OLD.sazito_order_number), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- sazito_orders
CREATE TRIGGER trg_audit_sazito_orders_ins AFTER INSERT ON sazito_orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'sazito_orders', CAST(NEW.sazito_id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('sazito_id', NEW.sazito_id, 'order_number', NEW.order_number, 'placed_at', NEW.placed_at, 'sazito_status', NEW.sazito_status, 'fingerprint', NEW.fingerprint, 'state', NEW.state, 'order_id', NEW.order_id, 'is_linked', NEW.is_linked, 'ignore_reason', NEW.ignore_reason, 'decided_fingerprint', NEW.decided_fingerprint, 'decided_by', NEW.decided_by, 'decided_at', NEW.decided_at, 'received_at', NEW.received_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_sazito_orders_upd AFTER UPDATE ON sazito_orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'sazito_orders', CAST(NEW.sazito_id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'sazito_id' AS k, OLD.sazito_id AS o, NEW.sazito_id AS n
        UNION ALL SELECT 'order_number' AS k, OLD.order_number AS o, NEW.order_number AS n
        UNION ALL SELECT 'placed_at' AS k, OLD.placed_at AS o, NEW.placed_at AS n
        UNION ALL SELECT 'sazito_status' AS k, OLD.sazito_status AS o, NEW.sazito_status AS n
        UNION ALL SELECT 'fingerprint' AS k, OLD.fingerprint AS o, NEW.fingerprint AS n
        UNION ALL SELECT 'state' AS k, OLD.state AS o, NEW.state AS n
        UNION ALL SELECT 'order_id' AS k, OLD.order_id AS o, NEW.order_id AS n
        UNION ALL SELECT 'is_linked' AS k, OLD.is_linked AS o, NEW.is_linked AS n
        UNION ALL SELECT 'ignore_reason' AS k, OLD.ignore_reason AS o, NEW.ignore_reason AS n
        UNION ALL SELECT 'decided_fingerprint' AS k, OLD.decided_fingerprint AS o, NEW.decided_fingerprint AS n
        UNION ALL SELECT 'decided_by' AS k, OLD.decided_by AS o, NEW.decided_by AS n
        UNION ALL SELECT 'decided_at' AS k, OLD.decided_at AS o, NEW.decided_at AS n
        UNION ALL SELECT 'received_at' AS k, OLD.received_at AS o, NEW.received_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_sazito_orders_del AFTER DELETE ON sazito_orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'sazito_orders', CAST(OLD.sazito_id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('sazito_id', OLD.sazito_id, 'order_number', OLD.order_number, 'placed_at', OLD.placed_at, 'sazito_status', OLD.sazito_status, 'fingerprint', OLD.fingerprint, 'state', OLD.state, 'order_id', OLD.order_id, 'is_linked', OLD.is_linked, 'ignore_reason', OLD.ignore_reason, 'decided_fingerprint', OLD.decided_fingerprint, 'decided_by', OLD.decided_by, 'decided_at', OLD.decided_at, 'received_at', OLD.received_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- sazito_variants
CREATE TRIGGER trg_audit_sazito_variants_ins AFTER INSERT ON sazito_variants
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'sazito_variants', CAST(NEW.variant_id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('variant_id', NEW.variant_id, 'sazito_product_id', NEW.sazito_product_id, 'sku', NEW.sku, 'title', NEW.title, 'product_id', NEW.product_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_sazito_variants_upd AFTER UPDATE ON sazito_variants
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'sazito_variants', CAST(NEW.variant_id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'variant_id' AS k, OLD.variant_id AS o, NEW.variant_id AS n
        UNION ALL SELECT 'sazito_product_id' AS k, OLD.sazito_product_id AS o, NEW.sazito_product_id AS n
        UNION ALL SELECT 'sku' AS k, OLD.sku AS o, NEW.sku AS n
        UNION ALL SELECT 'title' AS k, OLD.title AS o, NEW.title AS n
        UNION ALL SELECT 'product_id' AS k, OLD.product_id AS o, NEW.product_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_sazito_variants_del AFTER DELETE ON sazito_variants
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'sazito_variants', CAST(OLD.variant_id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('variant_id', OLD.variant_id, 'sazito_product_id', OLD.sazito_product_id, 'sku', OLD.sku, 'title', OLD.title, 'product_id', OLD.product_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- sazito_discount_codes
CREATE TRIGGER trg_audit_sazito_discount_codes_ins AFTER INSERT ON sazito_discount_codes
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'sazito_discount_codes', CAST(NEW.code AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('code', NEW.code, 'reason_id', NEW.reason_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_sazito_discount_codes_upd AFTER UPDATE ON sazito_discount_codes
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'sazito_discount_codes', CAST(NEW.code AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'code' AS k, OLD.code AS o, NEW.code AS n
        UNION ALL SELECT 'reason_id' AS k, OLD.reason_id AS o, NEW.reason_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_sazito_discount_codes_del AFTER DELETE ON sazito_discount_codes
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'sazito_discount_codes', CAST(OLD.code AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('code', OLD.code, 'reason_id', OLD.reason_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- sazito_payment_types
CREATE TRIGGER trg_audit_sazito_payment_types_ins AFTER INSERT ON sazito_payment_types
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'sazito_payment_types', CAST(NEW.code AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('code', NEW.code, 'title', NEW.title, 'payment_method_id', NEW.payment_method_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_sazito_payment_types_upd AFTER UPDATE ON sazito_payment_types
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'sazito_payment_types', CAST(NEW.code AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'code' AS k, OLD.code AS o, NEW.code AS n
        UNION ALL SELECT 'title' AS k, OLD.title AS o, NEW.title AS n
        UNION ALL SELECT 'payment_method_id' AS k, OLD.payment_method_id AS o, NEW.payment_method_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_sazito_payment_types_del AFTER DELETE ON sazito_payment_types
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'sazito_payment_types', CAST(OLD.code AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('code', OLD.code, 'title', OLD.title, 'payment_method_id', OLD.payment_method_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- sazito_link
CREATE TRIGGER trg_audit_sazito_link_ins AFTER INSERT ON sazito_link
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'sazito_link', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'import_from', NEW.import_from, 'credit_reason_id', NEW.credit_reason_id, 'sale_suggestion_id', NEW.sale_suggestion_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_sazito_link_upd AFTER UPDATE ON sazito_link
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'sazito_link', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'import_from' AS k, OLD.import_from AS o, NEW.import_from AS n
        UNION ALL SELECT 'credit_reason_id' AS k, OLD.credit_reason_id AS o, NEW.credit_reason_id AS n
        UNION ALL SELECT 'sale_suggestion_id' AS k, OLD.sale_suggestion_id AS o, NEW.sale_suggestion_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_sazito_link_del AFTER DELETE ON sazito_link
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'sazito_link', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'import_from', OLD.import_from, 'credit_reason_id', OLD.credit_reason_id, 'sale_suggestion_id', OLD.sale_suggestion_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
