-- ============================================================
-- Orders waiting for materials («در انتظار متریال», docs/accounting-rules.md section 25)
--
-- orders.ordered_at: the moment the sale was made. A new order (a sale, a consignment sale) stores it equal to its
-- order_date. A paid order that waits for materials takes nothing from stock and is in no report until «ساخت و ارسال»
-- books it: its order_date (the booking moment every report uses) then moves to the fulfilment moment and ordered_at
-- keeps the sale moment. NULL (every order that existed before this migration) means "ordered_at = order_date".
-- No backfill: a backfill would only copy order_date, and NULL already says exactly that; it also keeps this
-- migration additive (one nullable column, no row touched, no audit row written).
--
-- The audit triggers of orders are recreated so that the new column is logged (db/audit.py audit_trigger_sql output).
-- ============================================================

ALTER TABLE orders ADD COLUMN ordered_at TEXT;

DROP TRIGGER trg_audit_orders_ins;
DROP TRIGGER trg_audit_orders_upd;
DROP TRIGGER trg_audit_orders_del;

-- orders
CREATE TRIGGER trg_audit_orders_ins AFTER INSERT ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'orders', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'invoice_number', NEW.invoice_number, 'order_date', NEW.order_date, 'status', NEW.status, 'channel', NEW.channel, 'customer_name', NEW.customer_name, 'shipping_charge', NEW.shipping_charge, 'postage_cost', NEW.postage_cost, 'transaction_fee', NEW.transaction_fee, 'notes', NEW.notes, 'packaging_kit_id', NEW.packaging_kit_id, 'packaging_cost', NEW.packaging_cost, 'stock_committed', NEW.stock_committed, 'payment_method_id', NEW.payment_method_id, 'payment_reference', NEW.payment_reference, 'paid_date', NEW.paid_date, 'expected_settlement_date', NEW.expected_settlement_date, 'paid_jalali_year', NEW.paid_jalali_year, 'paid_jalali_month', NEW.paid_jalali_month, 'settlement_id', NEW.settlement_id, 'void_reason', NEW.void_reason, 'voided_at', NEW.voided_at, 'replaces_order_id', NEW.replaces_order_id, 'consignee_id', NEW.consignee_id, 'ordered_at', NEW.ordered_at), c.actor, c.op_id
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
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_orders_del AFTER DELETE ON orders
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'orders', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'invoice_number', OLD.invoice_number, 'order_date', OLD.order_date, 'status', OLD.status, 'channel', OLD.channel, 'customer_name', OLD.customer_name, 'shipping_charge', OLD.shipping_charge, 'postage_cost', OLD.postage_cost, 'transaction_fee', OLD.transaction_fee, 'notes', OLD.notes, 'packaging_kit_id', OLD.packaging_kit_id, 'packaging_cost', OLD.packaging_cost, 'stock_committed', OLD.stock_committed, 'payment_method_id', OLD.payment_method_id, 'payment_reference', OLD.payment_reference, 'paid_date', OLD.paid_date, 'expected_settlement_date', OLD.expected_settlement_date, 'paid_jalali_year', OLD.paid_jalali_year, 'paid_jalali_month', OLD.paid_jalali_month, 'settlement_id', OLD.settlement_id, 'void_reason', OLD.void_reason, 'voided_at', OLD.voided_at, 'replaces_order_id', OLD.replaces_order_id, 'consignee_id', OLD.consignee_id, 'ordered_at', OLD.ordered_at), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;
