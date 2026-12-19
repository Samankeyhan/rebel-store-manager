"use client"

import { cn } from "@/lib/utils"
import { storeToday } from "@/lib/store-day"
import type { LoanScheduleRow } from "@/lib/api"
import { L } from "./copy"

/** The store's day, read on the client when called (never at build time). */
export const todayOf = () => storeToday(new Date(), null)

const CHIP: Record<LoanScheduleRow["status"], { text: string; cls: string }> = {
  PAID: { text: L.rowPaid, cls: "bg-profit-soft text-profit" },
  OVERDUE: { text: L.rowOverdue, cls: "bg-loss-soft text-loss" },
  DUE_SOON: { text: L.rowSoon, cls: "bg-warn-soft text-warn" },
  FUTURE: { text: L.rowFuture, cls: "bg-surface-2 text-text-2" },
}

/** The status of one installment row. */
export function RowChip({ status }: { status: LoanScheduleRow["status"] }) {
  const c = CHIP[status]
  return <span className={cn("inline-flex h-6 items-center rounded-md px-2 text-xs font-semibold whitespace-nowrap", c.cls)}>{c.text}</span>
}

/** Open / paid off. */
export function LoanChip({ status }: { status: "OPEN" | "PAID_OFF" }) {
  return (
    <span
      className={cn(
        "inline-flex h-6 items-center rounded-md px-2 text-xs font-semibold whitespace-nowrap",
        status === "OPEN" ? "bg-info-soft text-info" : "bg-profit-soft text-profit"
      )}
    >
      {status === "OPEN" ? L.open : L.paidOff}
    </span>
  )
}

/** Error text of a failed save: the Persian refusal (lib/api.ts put it on `message`), its code hidden when known. */
export function errorLine(e: unknown, fallback: string): { message: string; code: string } {
  const err = e as { message?: string; code?: string; status?: number }
  if (err && typeof err === "object" && "status" in err) {
    return { message: err.status === 0 ? fallback : (err.message ?? fallback), code: err.status === 0 ? "NET_TIMEOUT" : (err.code ?? `LOAN_${err.status}`) }
  }
  return { message: String(e), code: "UNKNOWN" }
}
