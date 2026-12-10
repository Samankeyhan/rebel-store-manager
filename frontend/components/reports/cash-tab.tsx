"use client"

import * as React from "react"
import { ChevronDown, HandCoins, Info } from "lucide-react"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { useLoad, type Loader } from "@/components/dashboard/use-dashboard-data"
import { cardClass } from "@/components/record-sale/primitives"
import {
  getCashProfit,
  getCashProfitMonths,
  type CashProfit,
  type CashProfitMonths,
  type ProfitAndLoss,
} from "@/lib/api"
import { wholeMonthLabel } from "@/lib/jalali"
import { apiRange, periodKey, type ReportPeriod } from "@/lib/report-period"
import { CASH_STATEMENT, cashChecks, lineAmount, lineSign, reconcile, type CashKey, type LineRole } from "@/lib/reports"
import { cn } from "@/lib/utils"
import { CheckLines, pnlChecks } from "./check-line"
import { CASH_EXPLAIN, R } from "./copy"
import { ReportNote } from "./report-bits"

const toneText = { profit: "text-profit", loss: "text-loss", plain: "" } as const
const signedTone = (v: number) => (v > 0 ? "text-profit" : v < 0 ? "text-loss" : "text-text-3")
const ALL_KEYS: CashKey[] = CASH_STATEMENT.flatMap((g) => g.lines.map((l) => l.key))

/** One line of the statement; it opens to what it means and how db/ computes it. */
function Line({
  k,
  role,
  value,
  open,
  onToggle,
  mobile,
}: {
  k: CashKey
  role: LineRole
  value: number
  open: boolean
  onToggle: () => void
  mobile: boolean
}) {
  const ex = CASH_EXPLAIN[k]
  const sign = lineSign(role, value)
  const isTotal = role === "total"
  const isResult = k === "distributable_profit"
  const panelId = `cash-explain-${k}`
  return (
    <div className={cn("border-b border-border last:border-b-0", isTotal && !isResult && "bg-surface-2", isResult && "bg-profit-soft")}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        title={R.explainAria(ex.label)}
        onClick={onToggle}
        className={cn(
          "grid w-full cursor-pointer grid-cols-[14px_minmax(0,1fr)_auto] items-center gap-x-3 text-start outline-none hover:bg-surface-2/70 focus-visible:ring-3 focus-visible:ring-ring/30 focus-visible:ring-inset",
          mobile ? "min-h-11 px-3.5 py-2 text-[13px]" : "min-h-11 px-5 py-2 text-[13.5px]",
          isTotal && "font-bold",
          isResult && !mobile && "min-h-14 text-base font-extrabold"
        )}
      >
        <span className={cn("text-center font-bold", toneText[sign.tone])} aria-hidden>
          {sign.glyph}
        </span>
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="min-w-0">{ex.label}</span>
          <ChevronDown className={cn("size-3.5 shrink-0 text-text-3 transition-transform", open && "rotate-180")} aria-hidden />
        </span>
        <span className={cn("text-end whitespace-nowrap", toneText[sign.tone])}>
          {(sign.glyph === "−" || sign.glyph === "+") && (
            <span className="sr-only">{sign.glyph === "+" ? R.signAdd : R.signSub}: </span>
          )}
          <Money value={lineAmount(role, value)} />
        </span>
      </button>
      <div
        id={panelId}
        hidden={!open}
        className={cn("flex flex-col gap-1.5 text-[12.5px] leading-[21px] text-text-2", mobile ? "px-3.5 pb-3 ps-[38px]" : "px-5 pb-3.5 ps-[46px]")}
      >
        <p className="text-heading">{ex.meaning}</p>
        <p>
          <b className="font-semibold text-text-3">{R.howTitle}: </b>
          {ex.how}
        </p>
      </div>
    </div>
  )
}

function Kpi({ label, value, caption }: { label: string; value: number; caption: string }) {
  return (
    <div className={cn(cardClass, "flex flex-col gap-1.5 px-5 py-[18px]")}>
      <span className="text-[13px] font-semibold text-text-2">{label}</span>
      <Money
        value={value}
        className={cn("text-[26px] leading-[38px] font-bold", signedTone(value))}
        unitClassName="text-[13px] text-text-3"
      />
      <span className="text-xs leading-5 text-text-3">{caption}</span>
    </div>
  )
}

/** Why the cash figure differs from the P&L: its net profit, what moves between the two, and the cash result. */
function Bridge({ bridge, mobile }: { bridge: CashProfit["bridge"]; mobile: boolean }) {
  const rows: { key: string; label: string; role: LineRole; value: number; count?: number }[] = [
    { key: "accrual", label: R.bridgeAccrual, role: "add", value: bridge.accrual_net_profit },
    {
      key: "notReceived",
      label: R.bridgeNotReceived,
      role: "subtract",
      value: bridge.booked_not_received,
      count: bridge.booked_not_received_count,
    },
    {
      key: "earlier",
      label: R.bridgeEarlier,
      role: "add",
      value: bridge.received_booked_earlier,
      count: bridge.received_booked_earlier_count,
    },
    { key: "difference", label: R.bridgeDifference, role: "add", value: bridge.settlement_difference },
    { key: "result", label: R.bridgeResult, role: "total", value: bridge.distributable_profit },
  ]
  return (
    <section aria-labelledby="cash-bridge" className={cn(cardClass, "overflow-hidden")}>
      <h3 id="cash-bridge" className={cn("border-b border-border font-bold text-heading", mobile ? "px-3.5 py-3 text-sm" : "px-5 py-3.5 text-[15px]")}>
        {R.bridgeTitle}
      </h3>
      <ul className="flex flex-col">
        {rows.map((r) => {
          const sign = lineSign(r.role, r.value)
          // «+» marks what is added to the accrual figure; the first row is the figure itself.
          const glyph = r.role === "add" && r.key !== "accrual" && r.value >= 0 ? "+" : sign.glyph
          return (
            <li
              key={r.key}
              className={cn(
                "grid grid-cols-[14px_minmax(0,1fr)_auto] items-center gap-x-3 border-b border-border py-2 text-[13px] last:border-b-0",
                mobile ? "px-3.5" : "px-5",
                r.role === "total" && "bg-surface-2 font-bold"
              )}
            >
              <span className={cn("text-center font-bold", toneText[sign.tone])} aria-hidden>
                {glyph}
              </span>
              <span className="min-w-0">
                {r.label}
                {r.count != null && r.count > 0 && <span className="text-text-3"> ({R.bridgeSales(r.count)})</span>}
              </span>
              <span className={cn("text-end whitespace-nowrap", toneText[sign.tone])}>
                <Money value={lineAmount(r.role, r.value)} />
              </span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Newest month first; «قابل تقسیم» is the running total less the payouts up to that month's end. */
function Months({ data, mobile }: { data: CashProfitMonths; mobile: boolean }) {
  const months = [...data.months].reverse()
  const name = (m: CashProfitMonths["months"][number]) => wholeMonthLabel({ from: m.start_date, to: m.end_date }) ?? m.start_date
  const running = (m: CashProfitMonths["months"][number]) => m.end_date >= data.today

  return (
    <section aria-labelledby="cash-months" className={cn(cardClass, "overflow-hidden")}>
      <div className={cn("flex flex-col gap-0.5 border-b border-border", mobile ? "px-3.5 py-3" : "px-5 py-3.5")}>
        <h3 id="cash-months" className={cn("font-bold text-heading", mobile ? "text-sm" : "text-[15px]")}>
          {R.monthsTitle}
        </h3>
        <span className="text-xs leading-5 text-text-3">{R.monthsNote}</span>
      </div>
      {mobile ? (
        <ul className="flex flex-col">
          {months.map((m) => (
            <li key={m.start_date} className="flex flex-col gap-1 border-b border-border px-3.5 py-3 text-[13px] last:border-b-0">
              <span className="flex items-center justify-between gap-2 font-bold">
                <span>
                  {name(m)}
                  {running(m) && <span className="text-[11.5px] font-normal text-text-3"> ({R.monthRunning})</span>}
                </span>
                <Money value={m.available} className={signedTone(m.available)} />
              </span>
              <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-text-3">
                <span>
                  {R.colDistributable}: <Money value={m.distributable_profit} className="text-text-2" />
                </span>
                <span>
                  {R.colCumulative}: <Money value={m.cumulative} className="text-text-2" />
                </span>
                <span>
                  {R.colPaidOut}: <Money value={m.paid_out} className="text-text-2" />
                </span>
                <span>
                  {R.colUndistributed}: <Money value={m.accrual_undistributed} className="text-text-2" />
                </span>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-[13px]">
            <thead>
              <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:whitespace-nowrap">
                <th scope="col" className="w-full text-start">
                  {R.colMonth}
                </th>
                <th scope="col" className="text-end">
                  {R.colDistributable}
                </th>
                <th scope="col" className="text-end">
                  {R.colCumulative}
                </th>
                <th scope="col" className="text-end">
                  {R.colPaidOut}
                </th>
                <th scope="col" className="text-end">
                  {R.colAvailable}
                </th>
                <th scope="col" className="text-end">
                  {R.colUndistributed}
                </th>
              </tr>
            </thead>
            <tbody>
              {months.map((m) => (
                <tr key={m.start_date} className="[&>td]:h-11 [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap">
                  <td>
                    {name(m)}
                    {running(m) && <span className="text-[11.5px] text-text-3"> ({R.monthRunning})</span>}
                  </td>
                  <td className={cn("text-end", signedTone(m.distributable_profit))}>
                    <Money value={m.distributable_profit} />
                  </td>
                  <td className="text-end text-text-2">
                    <Money value={m.cumulative} />
                  </td>
                  <td className="text-end text-text-2">
                    <Money value={m.paid_out} />
                  </td>
                  <td className={cn("text-end font-bold", signedTone(m.available))}>
                    <Money value={m.available} />
                  </td>
                  <td className="text-end text-text-3">
                    <Money value={m.accrual_undistributed} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

/**
 * «سود قابل تقسیم»: the cash-basis statement of the period (GET /reports/cash-profit), the bridge back to the P&L's net
 * profit, and the month-by-month table with payouts (GET /reports/cash-profit/months, not tied to the period). Every
 * amount is the API's; the screen only picks sign glyphs.
 */
export function CashTab({
  period,
  pnl,
  periodTitle,
  mobile,
}: {
  period: ReportPeriod
  pnl: Loader<ProfitAndLoss>
  periodTitle: string
  mobile: boolean
}) {
  const report = useLoad<CashProfit>("REPORTS", periodKey(period), () => getCashProfit(apiRange(period)))
  const months = useLoad<CashProfitMonths>("REPORTS", "cash-months", getCashProfitMonths)
  const [open, setOpen] = React.useState<ReadonlySet<CashKey>>(new Set())

  if (report.status === "loading" || months.status === "loading") return <LoadingBlock mobile={mobile} label={R.loadingAria} />
  if (report.status === "error" || months.status === "error")
    return (
      <ErrorBlock
        title={R.errorTitle}
        body={R.errorBody}
        retry={R.retry}
        onRetry={() => {
          if (report.status === "error") report.retry()
          if (months.status === "error") months.retry()
        }}
        mobile={mobile}
      />
    )
  if (months.data.months.length === 0)
    return <StateShell icon={HandCoins} mobile={mobile} title={R.cashEmptyTitle} body={R.cashEmptyBody} />

  const figures = report.data
  const { total } = months.data
  const [money, fromMoney, result, bridged] = cashChecks(figures)
  const allOpen = open.size === ALL_KEYS.length
  const toggle = (k: CashKey) =>
    setOpen((s) => {
      const next = new Set(s)
      if (next.has(k)) next.delete(k)
      else next.add(k)
      return next
    })

  const statement = (
    <section aria-labelledby="cash-title" className={cn(cardClass, "min-w-0 grow overflow-hidden")}>
      <div className={cn("flex flex-wrap items-end justify-between gap-x-4 gap-y-1 border-b border-border", mobile ? "px-3.5 py-3" : "px-5 py-4")}>
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 id="cash-title" className={cn("font-bold text-heading", mobile ? "text-[15px]" : "text-lg")}>
            {R.cashTitle(periodTitle)}
          </h2>
          <span className="text-xs text-text-3">{R.cashCaption}</span>
        </div>
        <button
          type="button"
          onClick={() => setOpen(allOpen ? new Set() : new Set(ALL_KEYS))}
          className="h-8 cursor-pointer rounded-md px-2 text-xs font-semibold text-primary outline-none hover:bg-surface-2 focus-visible:ring-3 focus-visible:ring-ring/30"
        >
          {allOpen ? R.hideAll : R.showAll}
        </button>
      </div>
      {CASH_STATEMENT.map((group) => (
        <div key={group.id} role="group" aria-label={R.cashGroups[group.id]}>
          <div className={cn("bg-surface-2/60 text-[11.5px] font-semibold text-text-3", mobile ? "px-3.5 py-1.5" : "px-5 py-1.5")}>
            {R.cashGroups[group.id]}
          </div>
          {group.lines.map((line) => (
            <Line
              key={line.key}
              k={line.key}
              role={line.role}
              value={figures[line.key]}
              open={open.has(line.key)}
              onToggle={() => toggle(line.key)}
              mobile={mobile}
            />
          ))}
        </div>
      ))}
      <CheckLines
        className={cn("border-t border-border", mobile ? "px-3.5 py-3" : "px-5 py-3")}
        checks={[
          { label: R.checkStatement(CASH_EXPLAIN.money_received.label), check: money },
          { label: R.checkStatement(CASH_EXPLAIN.profit_from_receipts.label), check: fromMoney },
          { label: R.checkStatement(CASH_EXPLAIN.distributable_profit.label), check: result },
          { label: R.checkBridge, check: bridged },
          ...(pnlChecks(pnl, (p) => [
            { label: R.checkBridgePnl, check: reconcile(p.net_profit, [figures.bridge.accrual_net_profit]) },
          ]) ?? []),
        ]}
      />
      {/* The P&L load failed: say that its comparison was not made. */}
      {pnl.status === "error" && <CheckLines className={mobile ? "px-3.5 pb-3" : "px-5 pb-3"} checks={null} />}
    </section>
  )

  const kpis = (
    <>
      <Kpi label={R.cashKpiPeriod} value={figures.distributable_profit} caption={R.cashKpiPeriodCaption} />
      <Kpi
        label={R.cashKpiAvailable}
        value={total.available}
        caption={R.cashKpiAvailableCaption(total.distributable_profit, total.paid_out)}
      />
    </>
  )

  const note = (
    <div role="note" className="flex items-start gap-2.5 rounded-xl bg-info-soft px-3.5 py-3 text-[12.5px] leading-[21px] text-text-2">
      <Info className="mt-0.5 size-[18px] shrink-0 text-info" aria-hidden />
      <span>{R.cashNote}</span>
    </div>
  )

  const returned =
    figures.returned_after_settlement > 0 ? (
      <ReportNote>
        <p>{R.returnedAfterSettlement(figures.returned_after_settlement)}</p>
      </ReportNote>
    ) : null

  if (mobile)
    return (
      <div className="flex flex-col gap-3">
        {kpis}
        {statement}
        <Bridge bridge={figures.bridge} mobile />
        {returned}
        {note}
        <Months data={months.data} mobile />
      </div>
    )

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-start gap-6">
        {statement}
        <aside className="flex w-[320px] shrink-0 flex-col gap-4">
          {kpis}
          <Bridge bridge={figures.bridge} mobile={false} />
          {returned}
          {note}
        </aside>
      </div>
      <Months data={months.data} mobile={false} />
    </div>
  )
}
