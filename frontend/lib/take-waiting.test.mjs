import assert from "node:assert/strict"
import { test } from "node:test"
import { askBeforeTaking, setTakeAsker } from "./take-waiting.ts"

const ORDERS = [{ order_id: 1, invoice_number: "INV-000001", items: [] }]
const refusal = (e) => (e.message === "wanted" ? ORDERS : null)
const refusedUnlessTaken = async (take) => {
  if (!take) throw new Error("wanted")
  return "taken"
}

test("with nobody to ask, the refusal stays", async () => {
  await assert.rejects(askBeforeTaking(refusedUnlessTaken, refusal), /wanted/)
})

test("take sends again, wait runs the waiting write, cancel keeps the refusal", async () => {
  const asked = []
  let answer = "take"
  const off = setTakeAsker(async (q) => (asked.push(q.canWait), answer))
  assert.equal(await askBeforeTaking(refusedUnlessTaken, refusal), "taken")
  answer = "wait"
  assert.equal(await askBeforeTaking(refusedUnlessTaken, refusal, async () => "waiting"), "waiting")
  await assert.rejects(askBeforeTaking(refusedUnlessTaken, refusal), /wanted/) // nothing can wait here
  answer = "cancel"
  await assert.rejects(askBeforeTaking(refusedUnlessTaken, refusal, async () => "waiting"), /wanted/)
  off()
  assert.deepEqual(asked, [false, true, false, true])
})

test("another error is not asked about", async () => {
  const off = setTakeAsker(async () => assert.fail("asked"))
  await assert.rejects(askBeforeTaking(async () => Promise.reject(new Error("other")), refusal), /other/)
  off()
})
