"use client"

import * as React from "react"
import { Info, TriangleAlert } from "lucide-react"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock } from "@/components/common/screen-states"
import { useLoad } from "@/components/dashboard/use-dashboard-data"
import { JalaliDatePicker } from "@/components/jalali-date-picker"
import { cardClass } from "@/components/record-sale/primitives"
import { getMoneyToCome, getReconciliation, type MoneyToCome, type Reconciliation } from "@/lib/api"
import { formatJalali, jalaliMonthName } from "@/lib/jalali"
import { reconciliationCheck, toComeChecks } from "@/lib/reports"
import { cn } from "@/lib/utils"
import { CheckLines } from "./check-line"
import { R } from "./copy"

const day = (iso: string) => formatJalali(iso)
const signedTone = (v: number) => (v > 0 ? "text-profit" : v < 0 ? "text-loss" : "text-text-3")

function OverdueBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-warn-soft px-1.5 py-0.5 text-[11px] font-semibold text-warn">
      <TriangleAlert className="size-3" aria-hidden />
      {R.overdue}
    </span>
  )
}

/** A cash amount and under it the profit it brings (null = not known yet). */
function CashProfit({ cash, profit, bold }: { cash: number; profit: number | null; bold?: boolean }) {
  return (
    <span className="flex shrink-0 flex-col items-end">
      <Money value={cash} className={cn("whitespace-nowrap", bold && "font-bold")} />
      <span className="text-[11.5px] whitespace-nowrap text-text-3">
        {R.profitLabel}: {profit === null ? R.profitUnknown : <Money value={profit} className={signedTone(profit)} />}
      </span>
    </span>
  )
}

function Row({ label, sub, badge, children }: { label: React.ReactNode; sub?: React.ReactNode; badge?: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-start justify-between gap-3 border-b border-border px-4 py-2.5 text-[13px] last:border-b-0">
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="flex flex-wrap items-center gap-1.5">
          {label}
          {badge && <OverdueBadge />}
        </span>
        {sub && <span className="text-xs leading-5 text-text-3">{sub}</span>}
      </span>
      {children}
    </li>
  )
}

/** One of the four sections: what it is, its figure, and its rows. */
function Section({
  id,
  title,
  hint,
  total,
  empty,
  footer,
  children,
}: {
  id: string
  title: string
  hint: string
  total: React.ReactNode
  /** Shown instead of the rows. */
  empty: string | null
  footer?: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <section aria-labelledby={id} className={cn(cardClass, "flex flex-col overflow-hidden")}>
      <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 id={id} className="text-sm font-bold text-heading">
            {title}
          </h3>
          <p className="text-xs leading-5 text-text-3">{hint}</p>
        </div>
        {total}
      </div>
      {empty ? <p className="px-4 py-4 text-[13px] text-text-3">{empty}</p> : children}
      {footer && <div className="mt-auto border-t border-border bg-surface-2 px-4 py-2.5 text-xs leading-5 text-text-2">{footer}</div>}
    </section>
  )
}

function Gateways({ gateway }: { gateway: MoneyToCome["gateway"] }) {
  const unrecorded = gateway.direct_unrecorded
  return (
    <Section
      id="tocome-gateway"
      title={R.gatewayTitle}
      hint={R.gatewayHint}
      total={<CashProfit cash={gateway.cash} profit={gateway.profit} bold />}
      empty={gateway.methods.length ? null : R.gatewayEmpty}
      footer={unrecorded.count ? R.gatewayDirect(unrecorded.count, unrecorded.cash) : undefined}
    >
      {gateway.methods.map((method) => (
        <div key={method.payment_method_id} role="group" aria-label={method.name}>
          <div className="bg-surface-2/60 px-4 py-1.5 text-[11.5px] font-semibold text-text-3 [overflow-wrap:anywhere]">{method.name}</div>
          <ul>
            {method.groups.map((g) => (
              <Row
                key={`${g.expected_date}|${g.jalali_year}|${g.jalali_month}`}
                label={g.expected_date ? R.gatewayExpected(day(g.expected_date)) : R.gatewayNoDate}
                badge={g.overdue}
                sub={
                  <>
                    {g.jalali_year != null && g.jalali_month != null &&
                      `${R.gatewayMonthOf(jalaliMonthName(g.jalali_year, g.jalali_month))} · `}
                    {R.ordersCount(g.count)}
                    {g.waiting_count > 0 && ` · ${R.gatewayWaiting(g.waiting_count)}`}
                  </>
                }
              >
                <CashProfit cash={g.cash} profit={g.waiting_count === g.count ? null : g.profit} />
              </Row>
            ))}
          </ul>
        </div>
      ))}
    </Section>
  )
}

function Unpaid({ unpaid }: { unpaid: MoneyToCome["unpaid"] }) {
  return (
    <Section
      id="tocome-unpaid"
      title={R.unpaidTitle}
      hint={unpaid.oldest_day ? `${R.unpaidHint} ${R.ordersCount(unpaid.count)} · ${R.unpaidOldest(day(unpaid.oldest_day))}` : R.unpaidHint}
      total={<CashProfit cash={unpaid.cash} profit={unpaid.profit} bold />}
      empty={unpaid.orders.length ? null : R.unpaidEmpty}
    >
      <ul>
        {unpaid.orders.map((o) => (
          <Row
            key={o.order_id}
            label={<bdi className="tabular-nums">{o.invoice_number ?? R.nil}</bdi>}
            sub={[day(o.sale_day), o.method_name].filter(Boolean).join(" · ")}
          >
            <CashProfit cash={o.cash} profit={o.profit} />
          </Row>
        ))}
      </ul>
    </Section>
  )
}

function Consignees({ consignees }: { consignees: MoneyToCome["consignees"] }) {
  const goods = (units: number, cost: number, price: number) => (
    <>
      {R.goodsOut}: {R.goodsUnits(units)} · {R.goodsAtCost} <Money value={cost} /> · {R.goodsAtPrice} <Money value={price} />
    </>
  )
  return (
    <Section
      id="tocome-consignees"
      title={R.consigneesTitle}
      hint={R.consigneesHint}
      total={<CashProfit cash={consignees.owed} profit={consignees.profit} bold />}
      empty={consignees.rows.length ? null : R.consigneesEmpty}
      footer={
        consignees.rows.length ? (
          <>
            {/* the total of several consignees; with one, its own row already says it */}
            {consignees.rows.length > 1 && (
              <span className="block">{goods(consignees.units_out, consignees.value_out_cost, consignees.value_out_price)}</span>
            )}
            <span className="text-text-3">{R.goodsOutHint}</span>
          </>
        ) : undefined
      }
    >
      <ul>
        {consignees.rows.map((c) => (
          <Row
            key={c.consignee_id}
            label={<bdi className="min-w-0 [overflow-wrap:anywhere]">{c.consignee_name}</bdi>}
            sub={c.units_out > 0 ? goods(c.units_out, c.value_out_cost, c.value_out_price) : R.goodsUnits(0)}
          >
            <CashProfit cash={c.owed} profit={c.profit} />
          </Row>
        ))}
      </ul>
    </Section>
  )
}

function Advances({ advances }: { advances: MoneyToCome["advances"] }) {
  return (
    <Section
      id="tocome-advances"
      title={R.advancesTitle}
      hint={R.advancesHint}
      total={<Money value={advances.cash} className="shrink-0 font-bold whitespace-nowrap" />}
      empty={advances.orders.length ? null : R.advancesEmpty}
    >
      <ul>
        {advances.orders.map((o) => (
          <Row key={o.order_id} label={<bdi className="tabular-nums">{o.invoice_number ?? R.nil}</bdi>} sub={day(o.receipt_day)}>
            <Money value={o.cash} className="shrink-0 whitespace-nowrap" />
          </Row>
        ))}
      </ul>
    </Section>
  )
}

type TimelineMonth = MoneyToCome["timeline"][number]

const monthName = (m: TimelineMonth) =>
  m.jalali_year != null && m.jalali_month != null ? jalaliMonthName(m.jalali_year, m.jalali_month) : R.noDate

function Timeline({ report, mobile }: { report: MoneyToCome; mobile: boolean }) {
  return (
    <section aria-labelledby="tocome-timeline" className={cn(cardClass, "overflow-hidden")}>
      <div className="flex flex-col gap-0.5 border-b border-border px-4 py-3">
        <h3 id="tocome-timeline" className="text-sm font-bold text-heading">
          {R.timelineTitle}
        </h3>
        <p className="text-xs leading-5 text-text-3">{R.timelineHint}</p>
      </div>
      {mobile ? (
        // three money columns do not fit a phone
        <ul>
          {report.timeline.map((m) => (
            <Row
              key={`${m.jalali_year}-${m.jalali_month}`}
              label={monthName(m)}
              sub={m.overdue_cash > 0 ? <span className="text-warn">{R.timelineOverdue(m.overdue_cash)}</span> : undefined}
            >
              <CashProfit cash={m.cash} profit={m.profit} />
            </Row>
          ))}
          <Row label={<span className="font-bold">{R.total}</span>}>
            <CashProfit cash={report.total.cash} profit={report.total.profit} bold />
          </Row>
        </ul>
      ) : (
      <div className="overflow-x-auto">
      <table className="w-full border-separate border-spacing-0 text-[13px] whitespace-nowrap">
        <thead>
          <tr className="text-xs font-semibold text-text-3 [&>th]:h-9 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4">
            <th scope="col" className="text-start">
              {R.colMonth}
            </th>
            <th scope="col" className="text-end">
              {R.cashLabel}
            </th>
            <th scope="col" className="text-end">
              {R.profitLabel}
            </th>
          </tr>
        </thead>
        <tbody>
          {report.timeline.map((m) => (
            <tr key={`${m.jalali_year}-${m.jalali_month}`} className="[&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:py-2.5">
              <td>
                <span className="flex flex-col">
                  <span>{monthName(m)}</span>
                  {m.overdue_cash > 0 && <span className="text-[11.5px] text-warn">{R.timelineOverdue(m.overdue_cash)}</span>}
                </span>
              </td>
              <td className="text-end">
                <Money value={m.cash} />
              </td>
              <td className={cn("text-end", signedTone(m.profit))}>
                <Money value={m.profit} />
              </td>
            </tr>
          ))}
          <tr className="font-bold [&>td]:bg-surface-2 [&>td]:px-4 [&>td]:py-2.5">
            <td>{R.total}</td>
            <td className="text-end">
              <Money value={report.total.cash} />
            </td>
            <td className={cn("text-end", signedTone(report.total.profit))}>
              <Money value={report.total.profit} />
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      )}
    </section>
  )
}

function ReconcileCard({ data }: { data: Reconciliation }) {
  const lines: { key: string; glyph: string; label: string; hint: string; value: number }[] = [
    { key: "cash", glyph: "", label: R.reconcileDistributable, hint: R.reconcileDistributableHint, value: data.distributable_profit },
    { key: "come", glyph: "+", label: R.reconcileToCome, hint: R.reconcileToComeHint, value: data.profit_to_come },
    // subtracted: a positive difference shows «−», a negative one «+»
    {
      key: "difference",
      glyph: data.settlement_differences < 0 ? "+" : "−",
      label: R.reconcileDifferences,
      hint: R.reconcileDifferencesHint,
      value: Math.abs(data.settlement_differences),
    },
    { key: "accrual", glyph: "=", label: R.reconcileAccrual, hint: R.reconcileAccrualHint, value: data.accrual_net_profit },
  ]
  return (
    <section aria-labelledby="tocome-reconcile" className={cn(cardClass, "overflow-hidden")}>
      <div className="flex flex-col gap-0.5 border-b border-border px-4 py-3">
        <h3 id="tocome-reconcile" className="text-sm font-bold text-heading">
          {R.reconcileTitle}
        </h3>
        <p className="text-xs leading-5 text-text-3">{R.reconcileHint}</p>
      </div>
      <ul>
        {lines.map((line) => (
          <li
            key={line.key}
            className={cn(
              "grid grid-cols-[14px_minmax(0,1fr)_auto] items-center gap-x-3 border-b border-border px-4 py-2 text-[13px]",
              line.key === "accrual" && "bg-surface-2 font-bold"
            )}
          >
            <span className="text-center font-bold text-text-2" aria-hidden>
              {line.glyph}
            </span>
            <span className="flex min-w-0 flex-col">
              <span>{line.label}</span>
              <span className="text-xs font-normal text-text-3">{line.hint}</span>
            </span>
            <Money value={line.value} className="whitespace-nowrap" />
          </li>
        ))}
        <li className="flex items-center justify-between gap-3 border-b border-border px-4 py-2 text-xs text-text-3">
          <span>{R.reconcileAdvances}</span>
          <Money value={data.advances} className="whitespace-nowrap" />
        </li>
      </ul>
      <CheckLines className="px-4 py-3" checks={[{ label: R.checkReconciliation, check: reconciliationCheck(data) }]} />
    </section>
  )
}

function Kpi({ label, value, hint, warning }: { label: string; value: number; hint: string; warning?: string | null }) {
  return (
    <div className={cn(cardClass, "flex min-w-0 flex-col gap-1.5 px-5 py-4")}>
      <span className="text-[13px] font-semibold text-text-2">{label}</span>
      <Money value={value} className="text-[24px] leading-[36px] font-bold" unitClassName="text-[13px] text-text-3" />
      <span className="text-xs leading-5 text-text-3">{hint}</span>
      {warning && <span className="text-xs leading-5 text-warn">{warning}</span>}
    </div>
  )
}

/**
 * «پول در راه»: GET /reports/money-to-come and /reports/reconciliation for one day (today unless picked; ?as_of= in the
 * URL). Four sections, the timeline and the reconciliation with the P&L. Every amount is the API's.
 */
export function ToComeTab({
  mobile,
  today,
  asOf,
  onAsOf,
}: {
  mobile: boolean
  today: string
  asOf: string
  onAsOf: (day: string) => void
}) {
  // Today is sent as "no date", so the server's own today applies.
  const wanted = asOf === today ? null : asOf
  const report = useLoad<MoneyToCome>("REPORTS", `tocome|${asOf}`, () => getMoneyToCome(wanted))
  const reconciliation = useLoad<Reconciliation>("REPORTS", `reconcile|${asOf}`, () => getReconciliation(wanted))

  const picker = (
    <div className={cn(cardClass, "flex flex-col gap-2 px-4 py-3")}>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="tocome-as-of" className="text-[13px] font-semibold text-text-2">
          {R.asOfLabel}
        </label>
        <JalaliDatePicker id="tocome-as-of" value={asOf} maxDate={today} onChange={(d) => onAsOf(d ?? today)} />
        {asOf !== today && (
          <button
            type="button"
            onClick={() => onAsOf(today)}
            className="h-9 cursor-pointer rounded-md px-2 text-xs font-semibold text-primary outline-none hover:bg-surface-2 focus-visible:ring-3 focus-visible:ring-ring/30"
          >
            {R.asOfToday}
          </button>
        )}
      </div>
      <p className="flex items-start gap-1.5 text-xs leading-5 text-text-3">
        <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        {asOf === today ? R.asOfNote : R.asOfPastNote}
      </p>
    </div>
  )

  let body: React.ReactNode
  if (report.status === "loading" || reconciliation.status === "loading")
    body = <LoadingBlock mobile={mobile} label={R.loadingAria} />
  else if (report.status === "error" || reconciliation.status === "error")
    body = (
      <ErrorBlock
        title={R.errorTitle}
        body={R.errorBody}
        retry={R.retry}
        onRetry={() => {
          if (report.status === "error") report.retry()
          if (reconciliation.status === "error") reconciliation.retry()
        }}
        mobile={mobile}
      />
    )
  else {
    const data = report.data
    const checks = toComeChecks(data)
    body = (
      <>
        <div className={cn("grid gap-3", !mobile && "grid-cols-2")}>
          <Kpi
            label={R.toComeCash}
            value={data.total.cash}
            hint={R.toComeCashHint}
            warning={data.total.unknown_profit_cash ? R.toComeUnknown(data.total.unknown_profit_cash) : null}
          />
          <Kpi label={R.toComeProfit} value={data.total.profit} hint={R.toComeProfitHint} />
        </div>
        <div className={cn("grid items-stretch gap-3", !mobile && "lg:grid-cols-2")}>
          <Gateways gateway={data.gateway} />
          <Unpaid unpaid={data.unpaid} />
          <Consignees consignees={data.consignees} />
          <Advances advances={data.advances} />
        </div>
        {/* side by side only on a wide screen: the timeline's three money columns need the room */}
        <div className={cn("grid items-start gap-3", !mobile && "xl:grid-cols-2")}>
          <Timeline report={data} mobile={mobile} />
          <ReconcileCard data={reconciliation.data} />
        </div>
        <CheckLines
          checks={[
            { label: R.checkToCome, check: checks.cash },
            { label: R.checkToComeProfit, check: checks.profit },
            { label: R.checkTimelineCash, check: checks.timelineCash },
            { label: R.checkTimelineProfit, check: checks.timelineProfit },
          ]}
        />
      </>
    )
  }

  return (
    <div className="flex flex-col gap-3">
      {picker}
      {body}
    </div>
  )
}
