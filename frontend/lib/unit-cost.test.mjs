// `npm test` — a material counted in ml or grams (accounting rules §28): its stored cost is the price of 1000, and nobody types or reads
// that. The purchase form's own path (typed text → what is sent → the preview's text) is played with the owner's numbers.
import { afterEach, test } from "node:test"
import assert from "node:assert/strict"
import { batchPreview, blendUnitCost, lineCost, purchaseUnitCost, recipeBatchTotal, recipeSums } from "./costing.ts"
import { formatUnitCost, moneyInputDisplay, moneyInputTextOf, parseMoneyInput, setCurrency } from "./money.ts"
import { parseDecimal } from "./persian-numbers.ts"
import { invoiceTotal, lineProblems, linesBody, pickId, purchaseLinePreview } from "./purchase-lines.ts"
import { setCostStockValue } from "./set-cost.ts"
import { DRAFT_KEY, loadDraft } from "./stocktake.ts"

const ML = "میلی‌لیتر"
/** The no-break space between a number and its unit, as a plain one. */
const plain = (text) => text.replaceAll("\u00a0", " ")
afterEach(() => setCurrency("TOMAN"))

/** What the purchase form does with the two fields of a line. */
function typed(item, qtyText, totalText) {
  const qty = parseDecimal(qtyText)
  const { rial, error } = parseMoneyInput(totalText)
  const line = { pick: pickId("MATERIAL", 23), itemType: "STOCK", qty, total: rial }
  return { qty, total: rial, error, problems: lineProblems([line]), body: linesBody([line]), preview: purchaseLinePreview(item, qty, rial) }
}
const newInk = { kind: "material", stock: 0, cost: 0, costPer: 1000 }
const inkInStock = { kind: "material", stock: 68.5, cost: 123_453_698, costPer: 1000 }

test("purchase form: 100 ml for 1,234,000 Toman is sent as typed and shown per ml", () => {
  for (const [qty, total] of [["100", "1234000"], ["۱۰۰", "۱٬۲۳۴٬۰۰۰"], ["١٠٠", "1,234,000"]]) {
    const line = typed(newInk, qty, total)
    assert.deepEqual(line.problems, [null])
    assert.deepEqual(line.body, [{ kind: "MATERIAL", item_id: 23, quantity_bought: 100, total_paid: 12_340_000 }])
    assert.equal(plain(formatUnitCost(line.preview.unit, 1000, ML)), "۱۲٬۳۴۰ تومان / میلی‌لیتر")
    assert.equal(line.preview.after, line.preview.unit)
  }
  assert.equal(invoiceTotal([12_340_000]), 12_340_000)
})

test("purchase form: the average with the ink that is there, as the server computes it (tests/test_api_units.py)", () => {
  const { preview } = typed(inkInStock, "100", "1234000")
  assert.equal(preview.unit, 123_400_000)
  assert.equal(preview.after, 123_421_830)
  assert.equal(plain(formatUnitCost(preview.after, 1000, ML)), "۱۲٬۳۴۲٫۲ تومان / میلی‌لیتر")
})

test("purchase form: 0.5 ml, 2.5 kg typed as 2500 g, and a total with a Toman decimal", () => {
  assert.equal(typed(newInk, "0.5", "6172.7").preview.unit, 123_454_000)
  const wrap = typed({ kind: "material", stock: 836, cost: 11_695_111, costPer: 1000 }, "۲۵۰۰", "۳٬۰۰۰٬۰۰۰")
  assert.equal(wrap.body[0].quantity_bought, 2500)
  assert.equal(plain(formatUnitCost(wrap.preview.unit, 1000, "گرم")), "۱٬۲۰۰ تومان / گرم")
})

test("purchase form: a product, a service and a material by the piece are as before", () => {
  assert.deepEqual(purchaseLinePreview({ kind: "product", stock: 3, cost: 10_010, costPer: 1 }, 1, 10_000), { unit: 10_000, after: 10_008 })
  assert.deepEqual(purchaseLinePreview({ kind: "service", stock: null, cost: 700, costPer: 1 }, 4, 3_000), { unit: 750, after: 750 })
  assert.equal(plain(formatUnitCost(1_800_005, 1, "عدد")), "۱۸۰٬۰۰۰٫۵ تومان")
})

test("a cost is written per ml with decimals, never per 1000", () => {
  assert.equal(plain(formatUnitCost(123_453_698, 1000, ML)), "۱۲٬۳۴۵٫۴ تومان / میلی‌لیتر")
  assert.equal(plain(formatUnitCost(120_000_000, 1000, ML)), "۱۲٬۰۰۰ تومان / میلی‌لیتر")
  setCurrency("RIAL")
  assert.equal(plain(formatUnitCost(123_453_698, 1000, ML)), "۱۲۳٬۴۵۴ ریال / میلی‌لیتر")
})

test("a cheap unit is not shown as 0", () => {
  assert.equal(plain(formatUnitCost(12_340, 1000, "گرم")), "۱٫۲۳۴ تومان / گرم")
  assert.equal(plain(formatUnitCost(99_999, 1000, "گرم")), "۱۰ تومان / گرم")
  assert.equal(plain(formatUnitCost(40, 1000, "گرم")), "۰٫۰۰۴ تومان / گرم")
  assert.equal(plain(formatUnitCost(0, 1000, "گرم")), "۰ تومان / گرم")
  setCurrency("RIAL")
  assert.equal(plain(formatUnitCost(12_340, 1000, "گرم")), "۱۲٫۳۴ ریال / گرم")
})

test("a price of one ml is typed with up to four Toman decimals and kept exactly", () => {
  const read = (text, currency) => parseMoneyInput(text, currency, false, 1000)
  assert.equal(read("12345.3698", "TOMAN").rial, 123_453_698)
  assert.equal(read("۱۲٬۳۴۵٫۴", "TOMAN").rial, 123_454_000)
  assert.equal(read("12345", "TOMAN").rial, 123_450_000)
  assert.equal(read(".5", "TOMAN").rial, 5_000)
  assert.equal(read("123453.698", "RIAL").rial, 123_453_698)
  assert.deepEqual([read("1.23456", "TOMAN").rial, read("1.23456", "TOMAN").error], [null, "unitDecimals"])
  assert.deepEqual([read("1.2345", "RIAL").rial, read("1.2345", "RIAL").error], [null, "unitDecimals"])
  assert.equal(read("9007199254740991", "RIAL").error, "tooLarge")
  assert.equal(read("-1", "TOMAN").error, "negative")
  assert.equal(parseMoneyInput("", "TOMAN", true, 1000).rial, undefined)
  for (const currency of ["TOMAN", "RIAL"])
    for (const rial of [0, 1, 40, 999, 123_453_698, 120_000_000]) assert.equal(read(moneyInputTextOf(rial, currency, 1000), currency).rial, rial)
  assert.equal(moneyInputDisplay(moneyInputTextOf(123_453_698, "TOMAN", 1000)), "۱۲٬۳۴۵٫۳۶۹۸")
  assert.equal(moneyInputTextOf(120_000_000, "TOMAN", 1000), "12000")
})

test("the same amount of ink costs the same in litres and in ml", () => {
  for (const [litres, ml] of [[0.0005, 0.5], [0.0685, 68.5], [0.0000001, 0.0001], [1.2345, 1234.5]]) {
    assert.equal(lineCost(ml, 123_453_698, 1000), lineCost(litres, 123_453_698))
  }
  assert.equal(setCostStockValue({ type: "STOCK", current_stock: 68.5, costPer: 1000 }, 123_453_698), 8_456_578)
  assert.equal(purchaseUnitCost(12_340_000, 100, 1000), purchaseUnitCost(12_340_000, 0.1))
  assert.equal(blendUnitCost(68.5, 123_453_698, 100, 12_340_000, true, 1000), blendUnitCost(0.0685, 123_453_698, 0.1, 12_340_000, true))
  const line = (quantity_needed, material_cost_per, cost_basis = "PER_UNIT") => ({
    material_id: 23, material_name: "Ink", material_type: "STOCK", material_unit: "x", quantity_needed, cost_basis, material_unit_cost: 123_453_698, material_cost_per,
  })
  const litres = [line(0.0005, 1), line(0.002, 1, "PER_BATCH")]
  const ml = [line(0.5, 1000), line(2, 1000, "PER_BATCH")]
  assert.equal(recipeBatchTotal(ml, 7), recipeBatchTotal(litres, 7))
  assert.deepEqual(recipeSums(ml), recipeSums(litres))
  const [a, b] = [batchPreview(litres, 7, () => 0.0685), batchPreview(ml, 7, () => 68.5)]
  assert.deepEqual([a.batchTotal, a.unitCost, a.maxBuildable], [b.batchTotal, b.unitCost, b.maxBuildable])
})

test("a stock count typed in litres before the update is thrown away, not read as ml", () => {
  const data = new Map([["rebel.stocktake.draft.v1", JSON.stringify({ version: 1, savedAt: "x", counts: { "M:23": "0.0685" } })]])
  const storage = { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) }
  assert.equal(loadDraft(storage, new Set(["M:23"])), null)
  assert.equal(data.size, 0)
  assert.notEqual(DRAFT_KEY, "rebel.stocktake.draft.v1")
})
