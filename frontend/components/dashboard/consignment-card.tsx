"use client"

import * as React from "react"
import Link from "next/link"
import { ChevronLeft } from "lucide-react"
import { C } from "@/components/consignment/copy"
import type { ConsignmentSummary } from "@/lib/api"
import { Amount, CardError, CardLoading, DashCard } from "./parts"
import type { Loader } from "./use-dashboard-data"

/**
 * «امانی»: what the consignees owe now («بدهی امانی») and the goods that are out of the shop with them (at cost and at the
 * price agreed), from GET /consignment/summary. The situation now, not the selected period. Shown only once the shop has a
 * consignee. Goods out are not P&L, and a consignee's payment is money received, not revenue and not a settlement.
 */
export function ConsignmentCard({ summary, mobile }: { summary: Loader<ConsignmentSummary>; mobile: boolean }) {
  const id = "dash-consignment"
  if (summary.status === "ready" && summary.data.consignees.length === 0) return null

  const link = (
    <Link
      href="/consignment"
      className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30"
    >
      {C.cardAll}
      <ChevronLeft className="size-4" aria-hidden />
    </Link>
  )

  if (summary.status !== "ready") {
    return (
      <DashCard id={id} title={C.cardTitle}>
        {summary.status === "error" ? <CardError title={C.cardError} code={summary.code} onRetry={summary.retry} mobile={mobile} /> : <CardLoading rows={2} />}
      </DashCard>
    )
  }

  const s = summary.data
  const owing = s.consignees.filter((c) => c.owed > 0)
  return (
    <DashCard id={id} title={C.cardTitle} caption={C.cardNote} aside={mobile ? undefined : link}>
      <dl className="grid grid-cols-1 gap-3 px-4 py-4 sm:grid-cols-3 md:px-5">
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{C.cardOwed}</dt>
          <dd className="text-[17px] font-bold">
            <Amount n={s.owed} />
          </dd>
          <dd className="text-xs text-text-3">{C.cardOwing(owing.length)}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{C.cardOut}</dt>
          <dd className="text-[17px] font-bold">
            <Amount n={s.value_out_cost} />
          </dd>
          <dd className="text-xs text-text-3">{C.units(s.units_out)}</dd>
        </div>
        <div className="flex flex-col gap-0.5">
          <dt className="text-xs text-text-3">{C.cardOutPrice}</dt>
          <dd className="text-[17px] font-bold">
            <Amount n={s.value_out_price} />
          </dd>
        </div>
      </dl>
      {mobile && <div className="px-4 pb-4">{link}</div>}
    </DashCard>
  )
}
