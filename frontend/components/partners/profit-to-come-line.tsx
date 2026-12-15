"use client"

import { Money } from "@/components/common/money"
import { S } from "./copy"

/**
 * «سهم از سود در راه: … (پس از دریافت به شرکای فعلی می‌رسد)»: for information only (accounting-rules §11). The profit still
 * to come is earned when its money arrives, by the partners of that month; this is what the share a partner holds, or
 * held, comes to, so the owner sees the gap before settling or changing shares. It changes no balance.
 */
export function ProfitToComeLine({ amount, becomes }: { amount: number; becomes: "current" | "new" }) {
  return (
    <span className="text-xs leading-[19px] text-text-3">
      {S.profitToCome}: <Money value={amount} className="font-semibold text-text-2" /> (
      {becomes === "current" ? S.profitToComeCurrent : S.profitToComeNew})
    </span>
  )
}
