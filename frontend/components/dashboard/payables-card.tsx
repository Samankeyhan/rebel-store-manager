"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { ChevronLeft } from "lucide-react"
import type { Payables } from "@/lib/api"
import { formatJalali, utcToLocal } from "@/lib/jalali"
import { payablesOverview } from "@/lib/payables"
import { D } from "./copy"
import { Amount, CardError, CardLoading, DashCard } from "./parts"
import type { Loader } from "./use-dashboard-data"

/**
 * «بدهی به تأمین‌کنندگان»: what the shop owes now, from GET /payables (db/supplier_payments.py: ACTIVE purchase invoices
 * minus their payment allocations; a cancelled purchase never counts). The situation now, not the selected period. Cash
 * and debt, never a P&L figure.
 */
export function PayablesCard({
  payables,
  timeZone,
  mobile,
}: {
  payables: Loader<Payables>
  timeZone: string
  mobile: boolean
}) {
  const id = "dash-payables"
  const link = (
    <Link
      href="/settlements?tab=payables"
      className="inline-flex shrink-0 items-center gap-1 text-[13px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30"
    >
      {D.payLink}
      <ChevronLeft className="size-4" aria-hidden />
    </Link>
  )

  if (payables.status !== "ready") {
    return (
      <DashCard id={id} title={D.payTitle} caption={D.payCaption}>
        {payables.status === "error" ? (
          <CardError title={D.payErrorTitle} code={payables.code} onRetry={payables.retry} mobile={mobile} />
        ) : (
          <CardLoading rows={2} />
        )}
      </DashCard>
    )
  }

  const { outstanding_total, suppliers } = payables.data
  const { invoices, oldest, top, more } = payablesOverview(suppliers)
  const oldestDay = oldest ? utcToLocal(oldest, timeZone)?.iso : null

  return (
    <DashCard id={id} title={D.payTitle} caption={D.payCaption} aside={mobile ? undefined : link}>
      {top.length === 0 ? (
        <p className="px-4 py-6 text-center text-[13px] text-text-3 md:px-5">{D.payEmpty}</p>
      ) : (
        <>
          <dl className="grid grid-cols-1 gap-3 px-4 py-4 sm:grid-cols-3 md:px-5">
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-text-3">{D.payTotal}</dt>
              <dd className="text-[17px] font-bold text-loss">
                <Amount n={outstanding_total} />
              </dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-text-3">{D.payInvoices}</dt>
              <dd className="text-[17px] font-bold">{D.payInvoiceCount(invoices)}</dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-text-3">{D.payOldest}</dt>
              <dd className="text-[17px] font-bold tabular-nums">{oldestDay ? formatJalali(oldestDay) : D.nil}</dd>
            </div>
          </dl>
          <div className="border-t border-border px-4 pt-3 pb-2 md:px-5">
            <h3 className="text-xs text-text-3">{D.payTop}</h3>
            <ul>
              {top.map((s) => (
                <li
                  key={s.supplier_id ?? "none"}
                  className="flex items-center justify-between gap-3 border-b border-border py-2.5 text-[13.5px] last:border-b-0"
                >
                  <ItemName className="font-semibold">{s.supplier_name ?? D.payNoSupplier}</ItemName>
                  <Amount n={s.outstanding} className="shrink-0 font-bold" />
                </li>
              ))}
            </ul>
            {more > 0 && <p className="pb-1 text-xs text-text-3">{D.payMore(more)}</p>}
          </div>
        </>
      )}
      {mobile && <div className="px-4 pb-4">{link}</div>}
    </DashCard>
  )
}
