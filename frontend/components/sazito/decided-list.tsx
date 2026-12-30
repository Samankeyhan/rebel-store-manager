"use client"

import * as React from "react"
import Link from "next/link"
import { Archive, Loader2, Undo2 } from "lucide-react"
import { ItemName } from "@/components/common/item-name"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { WriteBtn } from "@/components/common/write-only"
import { Alert, Btn, cardClass } from "@/components/record-sale/primitives"
import { listOrders, listSazitoOrders, putBackSazitoOrder, type SazitoRow } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { cn } from "@/lib/utils"
import { problemOf, staleCode, type Problem } from "./bits"
import { Q } from "./copy"

const PAGE = 30

type Load = { status: "loading" } | { status: "error" } | { status: "ready"; rows: SazitoRow[]; voided: ReadonlySet<number> }

/** The orders already decided: recorded (with a link to the order) or ignored (with the reason and «برگرداندن به صف»). */
export function DecidedList({
  view,
  attempt,
  timeZone,
  mobile,
  onDone,
  onStale,
  onRetry,
}: {
  view: "confirmed" | "ignored"
  attempt: number
  timeZone: string
  mobile: boolean
  onDone: (message: string) => void
  onStale: (why: string) => void
  onRetry: () => void
}) {
  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [shown, setShown] = React.useState(PAGE)
  const [busy, setBusy] = React.useState<number | null>(null)
  const [problem, setProblem] = React.useState<(Problem & { id: number }) | null>(null)

  React.useEffect(() => {
    let cancelled = false
    // A recorded order goes back to the queue only when its order was voided: the voided website orders say which.
    const voided = view === "confirmed" ? listOrders({ channel: "WEBSITE", status: "VOIDED" }) : Promise.resolve([])
    Promise.all([listSazitoOrders(view), voided]).then(
      ([rows, orders]) => !cancelled && setLoad({ status: "ready", rows, voided: new Set(orders.map((o) => o.id)) }),
      () => !cancelled && setLoad((l) => (l.status === "ready" ? l : { status: "error" }))
    )
    return () => {
      cancelled = true
    }
  }, [view, attempt])

  const putBack = async (row: SazitoRow) => {
    setBusy(row.sazito_id)
    setProblem(null)
    try {
      await putBackSazitoOrder(row.sazito_id, row.fingerprint)
      // Gone at once, not when the list has been read again: a second click would only be refused.
      setLoad((l) => (l.status === "ready" ? { ...l, rows: l.rows.filter((r) => r.sazito_id !== row.sazito_id) } : l))
      onDone(Q.putBackDone(row.order_number))
    } catch (e) {
      const code = staleCode(e)
      if (code) onStale(Q.stale[code](row.order_number))
      else setProblem({ ...problemOf(e, Q.errorBody), id: row.sazito_id })
    } finally {
      setBusy(null)
    }
  }

  if (load.status === "loading") return <LoadingBlock mobile={mobile} label={Q.loading} />
  if (load.status === "error")
    return <ErrorBlock title={Q.errorTitle} body={Q.errorBody} retry={Q.retry} onRetry={onRetry} mobile={mobile} />
  if (load.rows.length === 0)
    return <StateShell icon={Archive} title={view === "confirmed" ? Q.emptyConfirmed : Q.emptyIgnored} mobile={mobile} />

  return (
    <div className="flex flex-col gap-3">
      <ul className={cn(cardClass, "m-0 list-none overflow-hidden p-0")}>
        {load.rows.slice(0, shown).map((row) => {
          const voided = row.order_id != null && load.voided.has(row.order_id)
          return (
            <li key={row.sazito_id} className={cn("flex flex-col gap-2 border-b border-border last:border-b-0", mobile ? "px-3.5 py-3" : "px-5 py-3")}>
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                <span className="flex min-w-0 flex-col gap-0.5">
                  <ItemName className="text-sm font-semibold">{row.customer_name ?? Q.noName}</ItemName>
                  <span className="text-xs text-text-3 tabular-nums">
                    <bdi dir="ltr">{row.order_number}</bdi> · {formatJalaliDateTime(row.placed_at, timeZone)}
                    {row.is_linked === 1 && ` · ${Q.linkedMark}`}
                  </span>
                  {row.ignore_reason && <ItemName className="text-[13px] text-text-2">{row.ignore_reason}</ItemName>}
                  {row.decided_at && (
                    <span className="text-xs text-text-3">
                      <ItemName>{Q.by(row.decided_by ?? Q.none, formatJalaliDateTime(row.decided_at, timeZone))}</ItemName>
                    </span>
                  )}
                  {voided && <span className="text-xs font-medium text-loss">{Q.voided}</span>}
                </span>
                <span className="flex flex-wrap items-center gap-3">
                  <Money value={row.total} className="font-bold" />
                  {row.order_id != null && (
                    <Link href={`/orders/view/?id=${row.order_id}`} className="text-xs font-bold text-heading underline underline-offset-4">
                      {Q.openOrder}
                    </Link>
                  )}
                  {(view === "ignored" || voided) && (
                    <WriteBtn size="sm" className={mobile ? "h-11" : undefined} disabled={busy != null} onClick={() => void putBack(row)}>
                      {busy === row.sazito_id ? <Loader2 className="size-3.5 animate-spin" /> : <Undo2 className="size-3.5" />}
                      {Q.putBack}
                    </WriteBtn>
                  )}
                </span>
              </div>
              {problem?.id === row.sazito_id && <Alert tone="err">{problem.message}</Alert>}
            </li>
          )
        })}
      </ul>
      {load.rows.length > shown && (
        <Btn className="self-center" onClick={() => setShown((n) => n + PAGE)}>
          {Q.more(Math.min(PAGE, load.rows.length - shown))}
        </Btn>
      )}
    </div>
  )
}
