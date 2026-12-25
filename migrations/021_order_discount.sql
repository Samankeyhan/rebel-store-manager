-- ============================================================
-- Order discount («تخفیف کل فاکتور») and discount reasons («دلایل تخفیف»), docs/accounting-rules.md section 7
--
-- discount_reasons: the managed presets for line and order discounts (name_key is filled by init_db, db/name_keys.py).
-- default_amount (Rial) or default_bps (basis points), never both: what the sale form fills in when the reason is picked.
-- orders.order_discount_*: one discount on the whole sale: the amount taken, the percent when it was given as one (basis
-- points), and its reason (a preset, or a typed text). order_items.order_discount_share: the line's part of it, so a line's
-- revenue is list_price - discount_amount - order_discount_share. order_items.discount_reason_id: the preset of a line's own
-- discount; the typed discount_reason stays as it was.
--
-- Every existing order has no order discount (amount 0, shares 0): no figure changes.
-- Old line reasons: only the texts that are exactly 'First', 'Black Friday' or 'اعتبار' get the id of their preset. Every
-- other spelling is left alone. The audit triggers of the two tables are dropped before that and made again after it with
-- the new columns, so nothing is logged (like the backfills of earlier migrations). order_items has no updated_at.
-- ============================================================

CREATE TABLE discount_reasons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    name_key    TEXT,
    is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    default_amount INTEGER CHECK (default_amount IS NULL OR default_amount > 0),
    default_bps INTEGER CHECK (default_bps IS NULL OR default_bps BETWEEN 1 AND 10000),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT,
    CHECK (default_amount IS NULL OR default_bps IS NULL)
);

CREATE UNIQUE INDEX ux_discount_reasons_name_key ON discount_reasons(name_key) WHERE name_key IS NOT NULL;

INSERT INTO discount_reasons (name) VALUES ('خرید اول'), ('بلک فرایدی'), ('اعتبار'), ('کد تخفیف'), ('مشتری ثابت');

CREATE TRIGGER trg_discount_reasons_updated_at
AFTER UPDATE OF name, is_active, default_amount, default_bps ON discount_reasons
BEGIN
    UPDATE discount_reasons SET updated_at = datetime('now') WHERE id = NEW.id;
END;

DROP TRIGGER trg_audit_orders_ins;
DROP TRIGGER trg_audit_orders_upd;
DROP TRIGGER trg_audit_orders_del;
DROP TRIGGER trg_audit_order_items_ins;
DROP TRIGGER trg_audit_order_items_upd;
DROP TRIGGER trg_audit_order_items_del;

ALTER TABLE orders ADD COLUMN order_discount_amount INTEGER NOT NULL DEFAULT 0
    CHECK (order_discount_amount >= 0 AND (order_discount_amount = 0 OR channel <> 'CONSIGNMENT'));
ALTER TABLE orders ADD COLUMN order_discount_bps INTEGER
    CHECK (order_discount_bps IS NULL OR order_discount_bps BETWEEN 1 AND 10000);
ALTER TABLE orders ADD COLUMN order_discount_reason_id INTEGER REFERENCES discount_reasons(id);
ALTER TABLE orders ADD COLUMN order_discount_reason TEXT;

ALTER TABLE order_items ADD COLUMN order_discount_share INTEGER NOT NULL DEFAULT 0
    CHECK (order_discount_share >= 0 AND order_discount_share <= list_price - discount_amount);
ALTER TABLE order_items ADD COLUMN discount_reason_id INTEGER REFERENCES discount_reasons(id);

UPDATE order_items SET discount_reason_id = (SELECT id FROM discount_reasons WHERE name = 'خرید اول') WHERE discount_reason = 'First';
UPDATE order_items SET discount_reason_id = (SELECT id FROM discount_reasons WHERE name = 'بلک فرایدی') WHERE discount_reason = 'Black Friday';
UPDATE order_items SET discount_reason_id = (SELECT id FROM discount_reasons WHERE name = 'اعتبار') WHERE discount_reason = 'اعتبار';

-- discount_reasons
CREATE TRIGGER trg_audit_discount_reasons_ins AFTER INSERT ON discount_reasons
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'discount_reasons', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'name', NEW.name, 'is_active', NEW.is_active, 'default_amount', NEW.default_amount, 'default_bps', NEW.default_bps, 'created_at', NEW.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_discount_reasons_upd AFTER UPDATE ON discount_reasons
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'discount_reasons', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'name' AS k, OLD.name AS o, NEW.name AS n
        UNION ALL SELECT 'is_active' AS k, OLD.is_active AS o, NEW.is_active AS n
        UNION ALL SELECT 'default_amount' AS k, OLD.default_amount AS o, NEW.default_amount AS n
        UNION ALL SELECT 'default_bps' AS k, OLD.default_bps AS o, NEW.default_bps AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_discount_reasons_del AFTER DELETE ON discount_reasons
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'discount_reasons', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'name', OLD.name, 'is_active', OLD.is_active, 'default_amount', OLD.default_amount, 'default_bps', OLD.default_bps, 'created_at', OLD.created_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- orders
CREATE TRIGGER trg_audit_orders_ins AFTER INSERT ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'orders', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'invoice_number', NEW.invoice_number, 'order_date', NEW.order_date, 'status', NEW.status, 'channel', NEW.channel, 'customer_name', NEW.customer_name, 'shipping_charge', NEW.shipping_charge, 'postage_cost', NEW.postage_cost, 'transaction_fee', NEW.transaction_fee, 'notes', NEW.notes, 'packaging_kit_id', NEW.packaging_kit_id, 'packaging_cost', NEW.packaging_cost, 'stock_committed', NEW.stock_committed, 'payment_method_id', NEW.payment_method_id, 'payment_reference', NEW.payment_reference, 'paid_date', NEW.paid_date, 'expected_settlement_date', NEW.expected_settlement_date, 'paid_jalali_year', NEW.paid_jalali_year, 'paid_jalali_month', NEW.paid_jalali_month, 'settlement_id', NEW.settlement_id, 'void_reason', NEW.void_reason, 'voided_at', NEW.voided_at, 'replaces_order_id', NEW.replaces_order_id, 'consignee_id', NEW.consignee_id, 'ordered_at', NEW.ordered_at, 'order_discount_amount', NEW.order_discount_amount, 'order_discount_bps', NEW.order_discount_bps, 'order_discount_reason_id', NEW.order_discount_reason_id, 'order_discount_reason', NEW.order_discount_reason), c.actor, c.op_id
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
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_orders_del AFTER DELETE ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'orders', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'invoice_number', OLD.invoice_number, 'order_date', OLD.order_date, 'status', OLD.status, 'channel', OLD.channel, 'customer_name', OLD.customer_name, 'shipping_charge', OLD.shipping_charge, 'postage_cost', OLD.postage_cost, 'transaction_fee', OLD.transaction_fee, 'notes', OLD.notes, 'packaging_kit_id', OLD.packaging_kit_id, 'packaging_cost', OLD.packaging_cost, 'stock_committed', OLD.stock_committed, 'payment_method_id', OLD.payment_method_id, 'payment_reference', OLD.payment_reference, 'paid_date', OLD.paid_date, 'expected_settlement_date', OLD.expected_settlement_date, 'paid_jalali_year', OLD.paid_jalali_year, 'paid_jalali_month', OLD.paid_jalali_month, 'settlement_id', OLD.settlement_id, 'void_reason', OLD.void_reason, 'voided_at', OLD.voided_at, 'replaces_order_id', OLD.replaces_order_id, 'consignee_id', OLD.consignee_id, 'ordered_at', OLD.ordered_at, 'order_discount_amount', OLD.order_discount_amount, 'order_discount_bps', OLD.order_discount_bps, 'order_discount_reason_id', OLD.order_discount_reason_id, 'order_discount_reason', OLD.order_discount_reason), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- order_items
CREATE TRIGGER trg_audit_order_items_ins AFTER INSERT ON order_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'order_items', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'order_id', NEW.order_id, 'product_id', NEW.product_id, 'quantity', NEW.quantity, 'list_price', NEW.list_price, 'discount_amount', NEW.discount_amount, 'discount_reason', NEW.discount_reason, 'unit_price', NEW.unit_price, 'unit_cost_at_time', NEW.unit_cost_at_time, 'consignment_line_id', NEW.consignment_line_id, 'order_discount_share', NEW.order_discount_share, 'discount_reason_id', NEW.discount_reason_id), c.actor, c.op_id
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
        UNION ALL SELECT 'order_discount_share' AS k, OLD.order_discount_share AS o, NEW.order_discount_share AS n
        UNION ALL SELECT 'discount_reason_id' AS k, OLD.discount_reason_id AS o, NEW.discount_reason_id AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_order_items_del AFTER DELETE ON order_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'order_items', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'order_id', OLD.order_id, 'product_id', OLD.product_id, 'quantity', OLD.quantity, 'list_price', OLD.list_price, 'discount_amount', OLD.discount_amount, 'discount_reason', OLD.discount_reason, 'unit_price', OLD.unit_price, 'unit_cost_at_time', OLD.unit_cost_at_time, 'consignment_line_id', OLD.consignment_line_id, 'order_discount_share', OLD.order_discount_share, 'discount_reason_id', OLD.discount_reason_id), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
