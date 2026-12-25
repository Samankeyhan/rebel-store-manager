"use client"

import { Tag } from "lucide-react"
import { ItemName } from "@/components/common/item-name"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { useLoad, type Loader } from "@/components/dashboard/use-dashboard-data"
import { cardClass } from "@/components/record-sale/primitives"
import { getDiscountReport, type DiscountReport, type ProfitAndLoss } from "@/lib/api"
import { jalaliMonthName } from "@/lib/jalali"
import { formatNumber } from "@/lib/persian-numbers"
import { apiRange, periodKey, type ReportPeriod } from "@/lib/report-period"
import { discountChecks } from "@/lib/reports"
import { cn } from "@/lib/utils"
import { CheckLines, pnlChecks } from "./check-line"
import { R } from "./copy"
import { ReportNote } from "./report-bits"

type Figures = Pick<DiscountReport, "line_amount" | "order_amount" | "total" | "order_count">
type ReasonRow = DiscountReport["reasons"][number]

const rowKey = (r: ReasonRow) => (r.reason_id != null ? `p${r.reason_id}` : `t${r.name ?? ""}`)
const reasonName = (r: { name: string | null }) => r.name ?? R.noReason

/** One table (a list of rows on a phone): reasons, with their total. */
function ReasonTable({ title, rows, total, mobile }: { title: string; rows: ReasonRow[]; total: Figures; mobile: boolean }) {
  const id = `disc-${title}`
  if (mobile)
    return (
      <section aria-label={title} className={cn(cardClass, "overflow-hidden")}>
        <div className="flex items-baseline justify-between gap-3 border-b border-border px-3.5 py-3">
          <h2 className="text-sm font-bold text-heading">{title}</h2>
          <Money value={total.total} className="font-bold" />
        </div>
        <ul>
          {rows.map((r) => (
            <li key={rowKey(r)} className="flex flex-col gap-1 border-b border-border px-3.5 py-2.5 text-[13px] last:border-b-0">
              <span className="flex items-start justify-between gap-3">
                <ItemName className={cn("font-semibold", r.name == null && "text-text-3")}>{reasonName(r)}</ItemName>
                <Money value={r.total} className="font-bold" />
              </span>
              <span className="flex flex-wrap gap-x-3 text-xs text-text-3">
                <span>
                  {R.discLines}: <Money value={r.line_amount} />
                </span>
                <span>
                  {R.discOrder}: <Money value={r.order_amount} />
                </span>
                <span>{R.ordersCount(r.order_count)}</span>
              </span>
            </li>
          ))}
        </ul>
      </section>
    )
  const cells = (f: Figures) => (
    <>
      <td className="text-end">
        <Money value={f.line_amount} />
      </td>
      <td className="text-end">
        <Money value={f.order_amount} />
      </td>
      <td className="text-end font-bold">
        <Money value={f.total} />
      </td>
      <td className="text-end tabular-nums">{formatNumber(f.order_count)}</td>
    </>
  )
  return (
    <section aria-labelledby={id} className={cn(cardClass, "overflow-hidden")}>
      <h2 id={id} className="border-b border-border px-5 py-4 text-base font-bold text-heading">
        {title}
      </h2>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-[13.5px]">
          <thead>
            <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:text-end [&>th]:whitespace-nowrap">
              <th scope="col" className="w-full text-start!">
                {R.colReason}
              </th>
              <th scope="col">{R.discLines}</th>
              <th scope="col">{R.discOrder}</th>
              <th scope="col">{R.total}</th>
              <th scope="col">{R.colOrders}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={rowKey(r)} className="hover:[&>td]:bg-surface-2 [&>td]:h-12 [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap">
                <td className="whitespace-normal!">
                  <ItemName className={cn("font-semibold", r.name == null && "text-text-3")}>{reasonName(r)}</ItemName>
                </td>
                {cells(r)}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="font-bold [&>td]:h-12 [&>td]:bg-surface-2 [&>td]:px-4 [&>td]:whitespace-nowrap">
              <td>{R.total}</td>
              {cells(total)}
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  )
}

/**
 * «تخفیف‌ها»: GET /reports/discounts for the period (accounting-rules §9): what customers got off, by reason and by
 * Jalali month, checked against the two discount lines of the P&L. The price cut of consignment sales is another
 * thing (a price agreed with the consignee), so it stands apart and in no total.
 */
export function DiscountsTab({ period, pnl, mobile }: { period: ReportPeriod; pnl: Loader<ProfitAndLoss>; mobile: boolean }) {
  const load = useLoad<DiscountReport>("REPORTS", periodKey(period), () => getDiscountReport(apiRange(period)))
  if (load.status === "loading") return <LoadingBlock mobile={mobile} label={R.loadingAria} />
  if (load.status === "error")
    return <ErrorBlock title={R.errorTitle} body={R.errorBody} retry={R.retry} onRetry={load.retry} mobile={mobile} />
  const data = load.data
  const checks = pnlChecks(pnl, (p) => {
    const c = discountChecks(data, p)
    return [
      { label: R.checkDiscountLines, check: c.lines },
      { label: R.checkDiscountOrders, check: c.orders },
      { label: R.checkDiscountMonths, check: c.months },
    ]
  })
  const consignment = data.consignment_price_cut > 0 && (
    <section aria-label={R.consignmentCut} className={cn(cardClass, "flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1", mobile ? "px-3.5 py-3" : "px-5 py-4")}>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="text-sm font-semibold">{R.consignmentCut}</span>
        <span className="text-xs text-text-3">{R.consignmentCutHint}</span>
      </span>
      <Money value={data.consignment_price_cut} className="font-bold" />
    </section>
  )
  return (
    <div className={cn("flex flex-col", mobile ? "gap-3" : "gap-5")}>
      {data.reasons.length === 0 ? (
        <StateShell icon={Tag} mobile={mobile} title={R.discountsEmptyTitle} body={R.discountsEmptyBody} />
      ) : (
        <>
          <ReasonTable title={R.discountsByReason} rows={data.reasons} total={data} mobile={mobile} />
          {data.months.length > 1 &&
            data.months.map((m) => (
              <ReasonTable
                key={`${m.jalali_year}-${m.jalali_month}`}
                title={jalaliMonthName(m.jalali_year, m.jalali_month)}
                rows={m.reasons}
                total={m}
                mobile={mobile}
              />
            ))}
        </>
      )}
      {consignment}
      <CheckLines checks={checks} />
      <ReportNote>
        <span>{R.discountsNote}</span>
      </ReportNote>
    </div>
  )
}
