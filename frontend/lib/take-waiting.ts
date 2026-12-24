/**
 * «ثبت در انتظار متریال» or «برداشت از موجودی» (accounting-rules section 25): the server refuses a write that takes stock
 * older waiting orders need (STOCK_WANTED_BY_WAITING) and `apiFetch` asks here. The dialog registers itself as the one
 * who answers; this file has no React, so `npm test` can run it.
 */

/** The header that says «برداشت از موجودی» (api/main.py). */
export const TAKE_HEADER = "X-Take-Waiting-Stock"

export type WantedItem = {
  item_type: string
  item_id: number
  item_name: string
  unit: string
  needed: number
  missing: number
}
export type WantedOrder = { order_id: number; invoice_number: string | null; items: WantedItem[] }
export type TakeChoice = "wait" | "take" | "cancel"
export type TakeQuestion = { orders: WantedOrder[]; canWait: boolean }

type Asker = (question: TakeQuestion) => Promise<TakeChoice>

let asker: Asker | null = null

/** Register the dialog; returns the way to take it off again. */
export function setTakeAsker(next: Asker): () => void {
  asker = next
  return () => {
    if (asker === next) asker = null
  }
}

/** With nobody to ask, the answer is «انصراف»: nothing is taken unasked. */
export function askTake(question: TakeQuestion): Promise<TakeChoice> {
  return asker ? asker(question) : Promise.resolve("cancel")
}

/**
 * Run a write; when it is refused for waiting orders, ask and act: «take» sends it again with the header, «wait» runs the
 * caller's waiting write, anything else leaves the refusal to the caller. `refusal` reads the orders from an error (null:
 * another error).
 */
export async function askBeforeTaking<T>(
  send: (take: boolean) => Promise<T>,
  refusal: (error: unknown) => WantedOrder[] | null,
  waiting?: () => Promise<T>
): Promise<T> {
  try {
    return await send(false)
  } catch (error) {
    const orders = refusal(error)
    if (orders == null) throw error
    const choice = await askTake({ orders, canWait: waiting != null })
    if (choice === "take") return send(true)
    if (choice === "wait" && waiting) return waiting()
    throw error
  }
}
