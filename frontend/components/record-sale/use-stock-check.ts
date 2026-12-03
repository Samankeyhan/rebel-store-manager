"use client"

import * as React from "react"
import { getShoppingList, stockCheck, type ShoppingItem, type StockCheck } from "@/lib/api"
import { checkKey, stockCheckBody, type KitPick, type StockCheckLine } from "@/lib/awaiting"

/** The sale form's stock check (POST /orders/stock-check, read-only): idle until the lines can be checked. */
export type StockCheckState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "ready"; check: StockCheck }
  /** Couldn't check (network/server). Not a block: POST /orders makes the real decision. */
  | { status: "failed" }

const PAUSE_MS = 350

/**
 * Asks the backend whether the lines and kit fit the stock, a moment after the form stops changing. Only the lines'
 * products and quantities, the channel and the kit matter (`checkKey`): a price or a note does not ask again.
 * `enabled` false (an edit of a saved order) never asks.
 */
export function useStockCheck(
  channel: string,
  lines: readonly StockCheckLine[],
  kit: KitPick,
  enabled: boolean
): StockCheckState {
  const key = enabled ? checkKey(channel, lines, kit) : null
  const [result, setResult] = React.useState<{ key: string; check: StockCheck | null } | null>(null)

  React.useEffect(() => {
    if (key == null) return
    const body = stockCheckBody(channel, lines, kit)
    if (body == null) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      stockCheck(body).then(
        (check) => !cancelled && setResult({ key, check }),
        () => !cancelled && setResult({ key, check: null })
      )
    }, PAUSE_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
    // The key says everything the check depends on; the body above is read from the same values.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  if (key == null) return { status: "idle" }
  if (!result || result.key !== key) return { status: "checking" }
  return result.check ? { status: "ready", check: result.check } : { status: "failed" }
}

/**
 * What the orders waiting for materials need together (the shopping list), read once when the form opens: the
 * warning that a sale takes stock they need. A failed read gives no warning (it is only a hint).
 */
export function useWaitingNeeds(enabled: boolean): ShoppingItem[] {
  const [items, setItems] = React.useState<ShoppingItem[]>([])
  React.useEffect(() => {
    if (!enabled) return
    let cancelled = false
    getShoppingList().then(
      (list) => !cancelled && setItems(list.items),
      () => undefined
    )
    return () => {
      cancelled = true
    }
  }, [enabled])
  return items
}
