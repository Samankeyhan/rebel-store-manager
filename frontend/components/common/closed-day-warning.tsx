"use client"

import * as React from "react"
import { Alert } from "@/components/record-sale/primitives"
import { closedPeriodSaleMessage, closedPeriodWarning } from "@/components/common/copy"
import { getClosingForDay, type ClosingSpan } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"

/**
 * The closing whose period contains `day` (accounting-rules section 11), or null: no day, none, not answered yet, or the
 * request failed. It only feeds a warning, so a failed request leaves the form as it was.
 */
export function useClosingForDay(day: string | null): ClosingSpan | null {
  const [result, setResult] = React.useState<{ day: string; closing: ClosingSpan | null } | null>(null)
  React.useEffect(() => {
    if (!day) return
    let cancelled = false
    getClosingForDay(day).then(
      (r) => {
        if (!cancelled) setResult({ day, closing: r.closing })
      },
      () => {}
    )
    return () => {
      cancelled = true
    }
  }, [day])
  return day && result?.day === day ? result.closing : null
}

/** The banner for a closing already known (the cancel and refund dialogs get it with their preview); nothing without one. */
export function ClosedPeriodNotice({ closing, sale = false }: { closing: ClosingSpan | null; sale?: boolean }) {
  if (!closing) return null
  const day = (iso: string) => formatJalali(iso, "yyyy/MM/dd")
  const text = sale ? closedPeriodSaleMessage : closedPeriodWarning
  return (
    <Alert tone="warn" icon="triangle">
      {text(day(closing.period_start), day(closing.period_end))}
    </Alert>
  )
}

/**
 * The banner of a form with a day field. It never blocks saving. `consignmentSale` words it for the one form the
 * backend does refuse on a closed day (section 24).
 */
export function ClosedDayWarning({ day, consignmentSale = false }: { day: string | null; consignmentSale?: boolean }) {
  return <ClosedPeriodNotice closing={useClosingForDay(day)} sale={consignmentSale} />
}
