-- The units of three materials (docs/accounting-rules.md section 28): ink from litre to millilitre, shrink wrap and the
-- adhesive bag from kilogram to gram. Every stored QUANTITY of them is multiplied by 1000; no amount of money changes.
--
-- materials.cost_per: how many units the stored cost is the price of. A cost is a whole Rial, and a cost per ml or gram
-- would not be one (123453.698), so the cost of these three stays exactly the number it was and now reads "Rial per 1000
-- units": value = quantity x cost / cost_per, rounded half-even once (db/costing.py, `per_unit`). 1 for every other material.
-- The costs frozen on movements, batches and purchases of a material are per the same cost_per.
--
-- The three are found by id AND their old unit, so on any other database (a new one, a test) nothing matches.
-- ROUND(..., 9) takes away binary noise only (0.06849999999999966 L is 68.5 ml).
--
-- updated_at must not change and nothing is written to the audit log: the update triggers are dropped for the UPDATEs and
-- made again, unchanged (materials: with cost_per). A logged change of product_recipe would also read as "the recipe
-- changed since the sale" (db/recipes.recipe_change_after) for every order.

ALTER TABLE materials ADD COLUMN cost_per INTEGER NOT NULL DEFAULT 1 CHECK (cost_per IN (1, 1000));

DROP TRIGGER trg_materials_updated_at;
DROP TRIGGER trg_audit_materials_ins;
DROP TRIGGER trg_audit_materials_upd;
DROP TRIGGER trg_audit_materials_del;
DROP TRIGGER trg_audit_material_purchases_upd;
DROP TRIGGER trg_audit_packaging_kit_items_upd;
DROP TRIGGER trg_audit_product_recipe_upd;
DROP TRIGGER trg_audit_production_batch_materials_upd;
DROP TRIGGER trg_audit_stock_movements_upd;

UPDATE materials
   SET cost_per      = 1000,
       unit          = CASE unit WHEN 'لیتر' THEN 'میلی‌لیتر' ELSE 'گرم' END,
       current_stock = ROUND(current_stock * 1000, 9),
       min_stock     = ROUND(min_stock * 1000, 9)
 WHERE type = 'STOCK'
   AND ((id = 23 AND unit = 'لیتر') OR (id IN (16, 17) AND unit = 'کیلوگرم'));

-- From here on "the three" are the materials with cost_per = 1000: the UPDATE above is the only thing that set it.

UPDATE product_recipe
   SET quantity_needed = ROUND(quantity_needed * 1000, 9)
 WHERE material_id IN (SELECT id FROM materials WHERE cost_per = 1000);

UPDATE packaging_kit_items
   SET quantity = ROUND(quantity * 1000, 9)
 WHERE material_id IN (SELECT id FROM materials WHERE cost_per = 1000);

UPDATE stock_movements
   SET quantity_change = ROUND(quantity_change * 1000, 9)
 WHERE item_type = 'MATERIAL' AND item_id IN (SELECT id FROM materials WHERE cost_per = 1000);

UPDATE production_batch_materials
   SET quantity_used = ROUND(quantity_used * 1000, 9)
 WHERE material_id IN (SELECT id FROM materials WHERE cost_per = 1000);

UPDATE material_purchases
   SET quantity_bought = ROUND(quantity_bought * 1000, 9)
 WHERE material_id IN (SELECT id FROM materials WHERE cost_per = 1000);

CREATE TRIGGER trg_materials_updated_at
AFTER UPDATE OF id, name, type, unit, current_stock, unit_cost, is_active, created_at, category_id, min_stock, cost_per ON materials
BEGIN
    UPDATE materials SET updated_at = datetime('now') WHERE id = NEW.id;
END;

-- materials
CREATE TRIGGER trg_audit_materials_ins AFTER INSERT ON materials
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, after_json, actor, op_id)
    SELECT 'materials', CAST(NEW.id AS TEXT), 'INSERT', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', NEW.id, 'name', NEW.name, 'type', NEW.type, 'unit', NEW.unit, 'current_stock', NEW.current_stock, 'unit_cost', NEW.unit_cost, 'is_active', NEW.is_active, 'created_at', NEW.created_at, 'category_id', NEW.category_id, 'min_stock', NEW.min_stock, 'cost_per', NEW.cost_per), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

CREATE TRIGGER trg_audit_materials_upd AFTER UPDATE ON materials
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'materials', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'name' AS k, OLD.name AS o, NEW.name AS n
        UNION ALL SELECT 'type' AS k, OLD.type AS o, NEW.type AS n
        UNION ALL SELECT 'unit' AS k, OLD.unit AS o, NEW.unit AS n
        UNION ALL SELECT 'current_stock' AS k, OLD.current_stock AS o, NEW.current_stock AS n
        UNION ALL SELECT 'unit_cost' AS k, OLD.unit_cost AS o, NEW.unit_cost AS n
        UNION ALL SELECT 'is_active' AS k, OLD.is_active AS o, NEW.is_active AS n
        UNION ALL SELECT 'created_at' AS k, OLD.created_at AS o, NEW.created_at AS n
        UNION ALL SELECT 'category_id' AS k, OLD.category_id AS o, NEW.category_id AS n
        UNION ALL SELECT 'min_stock' AS k, OLD.min_stock AS o, NEW.min_stock AS n
        UNION ALL SELECT 'cost_per' AS k, OLD.cost_per AS o, NEW.cost_per AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

CREATE TRIGGER trg_audit_materials_del AFTER DELETE ON materials
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, actor, op_id)
    SELECT 'materials', CAST(OLD.id AS TEXT), 'DELETE', COALESCE(c.operation, 'UNLABELLED'),
           json_object('id', OLD.id, 'name', OLD.name, 'type', OLD.type, 'unit', OLD.unit, 'current_stock', OLD.current_stock, 'unit_cost', OLD.unit_cost, 'is_active', OLD.is_active, 'created_at', OLD.created_at, 'category_id', OLD.category_id, 'min_stock', OLD.min_stock, 'cost_per', OLD.cost_per), c.actor, c.op_id
    FROM (SELECT 1) AS one LEFT JOIN audit_context AS c ON c.id = 1;
END;

-- material_purchases (as it was)
CREATE TRIGGER trg_audit_material_purchases_upd AFTER UPDATE ON material_purchases
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'material_purchases', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'purchase_invoice_id' AS k, OLD.purchase_invoice_id AS o, NEW.purchase_invoice_id AS n
        UNION ALL SELECT 'material_id' AS k, OLD.material_id AS o, NEW.material_id AS n
        UNION ALL SELECT 'quantity_bought' AS k, OLD.quantity_bought AS o, NEW.quantity_bought AS n
        UNION ALL SELECT 'total_paid' AS k, OLD.total_paid AS o, NEW.total_paid AS n
        UNION ALL SELECT 'unit_cost' AS k, OLD.unit_cost AS o, NEW.unit_cost AS n
        UNION ALL SELECT 'stock_movement_id' AS k, OLD.stock_movement_id AS o, NEW.stock_movement_id AS n
        UNION ALL SELECT 'cancel_movement_id' AS k, OLD.cancel_movement_id AS o, NEW.cancel_movement_id AS n
        UNION ALL SELECT 'item_cost_before' AS k, OLD.item_cost_before AS o, NEW.item_cost_before AS n
        UNION ALL SELECT 'item_cost_after' AS k, OLD.item_cost_after AS o, NEW.item_cost_after AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

-- packaging_kit_items (as it was)
CREATE TRIGGER trg_audit_packaging_kit_items_upd AFTER UPDATE ON packaging_kit_items
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'packaging_kit_items', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'kit_id' AS k, OLD.kit_id AS o, NEW.kit_id AS n
        UNION ALL SELECT 'material_id' AS k, OLD.material_id AS o, NEW.material_id AS n
        UNION ALL SELECT 'quantity' AS k, OLD.quantity AS o, NEW.quantity AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

-- product_recipe (as it was)
CREATE TRIGGER trg_audit_product_recipe_upd AFTER UPDATE ON product_recipe
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'product_recipe', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'product_id' AS k, OLD.product_id AS o, NEW.product_id AS n
        UNION ALL SELECT 'material_id' AS k, OLD.material_id AS o, NEW.material_id AS n
        UNION ALL SELECT 'quantity_needed' AS k, OLD.quantity_needed AS o, NEW.quantity_needed AS n
        UNION ALL SELECT 'cost_basis' AS k, OLD.cost_basis AS o, NEW.cost_basis AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

-- production_batch_materials (as it was)
CREATE TRIGGER trg_audit_production_batch_materials_upd AFTER UPDATE ON production_batch_materials
BEGIN
    INSERT INTO audit_log (entity_type, entity_id, action, operation, before_json, after_json, actor, op_id)
    SELECT 'production_batch_materials', CAST(NEW.id AS TEXT), 'UPDATE', COALESCE(c.operation, 'UNLABELLED'),
           json_group_object(d.k, d.o), json_group_object(d.k, d.n), c.actor, c.op_id
    FROM (
        SELECT 'id' AS k, OLD.id AS o, NEW.id AS n
        UNION ALL SELECT 'production_batch_id' AS k, OLD.production_batch_id AS o, NEW.production_batch_id AS n
        UNION ALL SELECT 'material_id' AS k, OLD.material_id AS o, NEW.material_id AS n
        UNION ALL SELECT 'quantity_used' AS k, OLD.quantity_used AS o, NEW.quantity_used AS n
        UNION ALL SELECT 'unit_cost_at_time' AS k, OLD.unit_cost_at_time AS o, NEW.unit_cost_at_time AS n
    ) AS d
    LEFT JOIN audit_context AS c ON c.id = 1
    WHERE d.o IS NOT d.n
    HAVING count(*) > 0;
END;

-- stock_movements (as it was)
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
