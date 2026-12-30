"use client"

import * as React from "react"
import Link from "next/link"
import { ArrowLeft, CircleCheck, Loader2, TriangleAlert, Undo2 } from "lucide-react"
import { ErrorCodeLine } from "@/components/common/error-code-line"
import { ItemName } from "@/components/common/item-name"
import { Money } from "@/components/common/money"
import { WriteBtn } from "@/components/common/write-only"
import { Alert, btnClass, cardClass } from "@/components/record-sale/primitives"
import { markSazitoHandled, putBackSazitoOrder, type SazitoOrder } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { formatMoney } from "@/lib/money"
import { changeRows, wasCancelled, type Change, type ChangeRow, type ChangedLine } from "@/lib/sazito"
import { cn } from "@/lib/utils"
import { problemOf, staleCode, type Problem } from "./bits"
import { FIELD_NAMES, FLAG_WORDS, Q } from "./copy"

/** An order that changed on Sazito after it was recorded or ignored: before → after, until «بررسی شد». */
export function ChangedCard({
  order,
  timeZone,
  mobile,
  onDone,
  onStale,
  moving,
}: {
  order: SazitoOrder
  timeZone: string
  mobile: boolean
  onDone: (message: string) => void
  onStale: (why: string) => void
  /** See NewCard. */
  moving: () => boolean
}) {
  const id = React.useId()
  const [busy, setBusy] = React.useState<"handled" | "back" | null>(null)
  const [problem, setProblem] = React.useState<Problem | null>(null)
  const changes = order.changes as Change[]
  const rows = changeRows(changes)
  const ignored = order.state === "IGNORED"

  const run = async (kind: "handled" | "back") => {
    if (moving()) return
    setBusy(kind)
    setProblem(null)
    try {
      if (kind === "handled") await markSazitoHandled(order.sazito_id, order.fingerprint)
      else await putBackSazitoOrder(order.sazito_id, order.fingerprint)
      onDone(kind === "handled" ? Q.handledDone(order.order_number) : Q.putBackDone(order.order_number))
    } catch (e) {
      const code = staleCode(e)
      if (code) return onStale(Q.stale[code](order.order_number))
      setProblem(problemOf(e, Q.errorBody))
      setBusy(null)
    }
  }

  return (
    <article aria-labelledby={`${id}-title`} className={cn(cardClass, "flex flex-col gap-3 border-loss-border", mobile ? "p-3.5" : "p-5")}>
      <header className="flex items-start gap-2.5">
        <TriangleAlert className="mt-0.5 size-5 shrink-0 text-loss" aria-hidden />
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 id={`${id}-title`} className="text-[15px] leading-[24px] font-bold text-loss">
            {ignored ? Q.ignoredChanged : wasCancelled(changes) ? Q.cancelledAfter : Q.changedAfter}
          </h3>
          <span className="text-[13px] text-text-2">
            <ItemName>{order.snapshot.customer_name ?? Q.noName}</ItemName>
          </span>
          <span className="text-xs text-text-3 tabular-nums">
            {Q.orderNumber("")}
            <bdi dir="ltr">{order.order_number}</bdi> · {formatJalaliDateTime(order.placed_at, timeZone)}
          </span>
        </div>
      </header>

      {rows.length > 0 ? (
        <ul className="m-0 flex list-none flex-col gap-2 rounded-[10px] bg-loss-soft p-3 text-[13px]">
          {rows.map((row, i) => (
            <li key={i} className="flex flex-col gap-0.5">
              <ItemName className="font-semibold">{row.kind === "line" ? row.title : (FIELD_NAMES[row.field] ?? row.field)}</ItemName>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <span className="sr-only">{Q.before}: </span>
                <span className="text-text-2">
                  <Side row={row} side="before" />
                </span>
                <ArrowLeft className="size-3.5 shrink-0 text-loss" aria-hidden />
                <span className="sr-only">{Q.after}: </span>
                <b className="text-loss">
                  <Side row={row} side="after" />
                </b>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[13px] text-text-2">{Q.noFigures}</p>
      )}

      <p className="text-xs leading-[19px] text-text-3">{ignored ? Q.changedHelpIgnored : Q.changedHelp}</p>
      {problem && (
        <Alert tone="err">
          {problem.message}
          <ErrorCodeLine code={problem.code} />
        </Alert>
      )}
      <footer className={cn("flex gap-2", mobile ? "flex-col" : "flex-wrap")}>
        {order.order_id != null && (
          <Link href={`/orders/view/?id=${order.order_id}`} className={btnClass("outline", mobile ? "lg" : "md", mobile ? "w-full" : undefined)}>
            {Q.openOrder}
          </Link>
        )}
        {ignored && (
          <WriteBtn size={mobile ? "lg" : "md"} className={mobile ? "w-full" : undefined} disabled={busy != null} onClick={() => void run("back")}>
            {busy === "back" ? <Loader2 className="size-4 animate-spin" /> : <Undo2 className="size-4" />}
            {Q.putBack}
          </WriteBtn>
        )}
        <WriteBtn
          variant="primary"
          size={mobile ? "lg" : "md"}
          className={mobile ? "w-full" : undefined}
          disabled={busy != null}
          aria-busy={busy === "handled" || undefined}
          onClick={() => void run("handled")}
        >
          {busy === "handled" ? <Loader2 className="size-4 animate-spin" /> : <CircleCheck className="size-4" />}
          {Q.handled}
        </WriteBtn>
      </footer>
    </article>
  )
}

function Side({ row, side }: { row: ChangeRow; side: "before" | "after" }) {
  if (row.kind === "money") return <Money value={row[side]} />
  if (row.kind === "flag") return <>{FLAG_WORDS[row.field]?.[row[side] ? 1 : 0] ?? Q.none}</>
  if (row.kind === "text") return row[side] ? <ItemName>{row[side]}</ItemName> : <>{Q.none}</>
  const line = row[side]
  if (!line) return <>{side === "before" ? Q.added : Q.removed}</>
  return <>{lineText(line, row.price || row.before == null || row.after == null)}</>
}

const lineText = (line: ChangedLine, price: boolean) =>
  price ? `${Q.quantity(line.quantity)}، ${Q.each(formatMoney(line.price))}` : Q.quantity(line.quantity)
