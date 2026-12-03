"use client"

import * as React from "react"
import Link from "next/link"
import { ChevronLeft } from "lucide-react"
import { A } from "@/components/awaiting/copy"
import type { AwaitingList } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { formatNumber } from "@/lib/persian-numbers"
import { Amount, CardError, CardLoading, DashCard } from "./parts"
import type { Loader } from "./use-dashboard-data"

/**
 * «در انتظار متریال»: how many paid orders wait for materials, the oldest sale among them and the money received for them
 * (cash, not profit: they are in no report until «ساخت و ارسال»), from GET /orders/awaiting. The situation now, not the
 * selected period. Hidden while nothing waits.
 */
export function AwaitingCard({
  awaiting,
  timeZone,
  mobile,
}: {
  awaiting: Loader<AwaitingList>
  timeZone: string
  mobile: boolean
}) {
  const id = "dash-awaiting"
  if (awaiting.status === "ready" && awaiting.data.summary.count === 0) return null

  const link = (
    <Link
      href="/orders/awaiting"
      className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30"
    >
      {A.cardLink}
      <ChevronLeft className="size-4" aria-hidden />
    </Link>
  )

  if (awaiting.status !== "ready") {
    return (
      <DashCard id={id} title={A.pageTitle}>
        {awaiting.status === "error" ? (
          <CardError title={A.loadError} code={awaiting.code} onRetry={awaiting.retry} mobile={mobile} />
        ) : (
          <CardLoading rows={2} />
        )}
      </DashCard>
    )
  }

  const { summary, orders } = awaiting.data
  const oldest = orders[0]
  const count = summary.count
  const canSend = orders.filter((o) => o.fifo_fulfillable === 1).length
  return (
    <DashCard id={id} title={A.pageTitle} caption={A.cardNote} aside={mobile ? undefined : link}>
      <dl className="grid grid-cols-1 gap-3 px-4 py-4 sm:grid-cols-3 md:px-5">
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{A.summaryCount}</dt>
          <dd className="text-[17px] font-bold tabular-nums">{formatNumber(count)}</dd>
          <dd className="text-xs text-text-3">{A.cardCanSend(canSend)}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{A.summaryOldest}</dt>
          <dd className="text-[17px] font-bold tabular-nums">
            {summary.oldest_order_date ? formatJalaliDateTime(summary.oldest_order_date, timeZone) : "—"}
          </dd>
          {oldest && <dd className="text-xs text-text-3">{A.cardDays(oldest.days_waiting)}</dd>}
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{A.summaryHeld}</dt>
          <dd className="text-[17px] font-bold">
            <Amount n={summary.money_held} />
          </dd>
          <dd className="text-xs text-text-3">{A.cardHeldNote}</dd>
        </div>
      </dl>
      {mobile && <div className="px-4 pb-4">{link}</div>}
    </DashCard>
  )
}
