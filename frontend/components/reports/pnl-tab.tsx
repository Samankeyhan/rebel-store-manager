"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { ChevronDown, Info } from "lucide-react"
import { Money } from "@/components/common/money"
import { cardClass } from "@/components/record-sale/primitives"
import { useLoad, type Loader } from "@/components/dashboard/use-dashboard-data"
import {
  getDiscountReport,
  getExpenseBreakdown,
  getProfitAndLossComparison,
  type DiscountReport,
  type ExpenseBreakdown,
  type ProfitAndLoss,
  type ProfitAndLossComparison,
} from "@/lib/api"
import { formatJalali, wholeMonthLabel } from "@/lib/jalali"
import { formatNumber } from "@/lib/persian-numbers"
import { apiRange, periodKey, type ReportPeriod } from "@/lib/report-period"
import {
  STATEMENT,
  STATEMENT_INFO,
  changeTenths,
  changeTone,
  shownChange,
  lineAmount,
  lineSign,
  percentText,
  ratioTenths,
  reconcile,
  statementChecks,
  type LineRole,
  type PnlKey,
} from "@/lib/reports"
import { cn } from "@/lib/utils"
import { CheckLines } from "./check-line"
import { PNL_EXPLAIN, R } from "./copy"

const GROUP_TITLES = {
  revenue: R.groupRevenue,
  orderCosts: R.groupOrderCosts,
  afterGross: R.groupAfterGross,
} as const

const ALL_KEYS: PnlKey[] = [...STATEMENT.flatMap((g) => g.lines.map((l) => l.key)), ...STATEMENT_INFO]

const toneText = { profit: "text-profit", loss: "text-loss", plain: "" } as const

const PLUS = "‎+"

/** One grid for every statement line, so the columns stay aligned. */
const GRID = "grid-cols-[14px_minmax(0,1fr)_180px_90px]"
const GRID_COMPARE = "grid-cols-[14px_minmax(0,1fr)_150px_62px_150px_140px_62px]"

const short = (iso: string) => formatJalali(iso, "yyyy/MM/dd")
const rangeLabel = (from: string, to: string) => wholeMonthLabel({ from, to }) ?? R.rangeText(short(from), short(to))

/** A part of a statement line shown under it (an expense category, a discount reason). */
type ExpenseLine = { id: number | string; name: string; current: number; previous: number | null; change: number | null }

/**
 * «سود و زیان»: every figure GET /reports/profit-and-loss returns, in the
 * order of accounting-rules §9, each row expandable to what it means and how
 * db/ computes it. Amounts are the API's; the screen only picks the sign
 * glyph from each figure's real sign and shows display ratios of revenue.
 * «مقایسه با دوره قبل» adds the previous period and the change, both computed
 * by GET /reports/profit-and-loss/comparison; the operating-expense line opens
 * to its categories.
 */
export function PnlTab({
  pnl,
  period,
  periodTitle,
  mobile,
}: {
  pnl: ProfitAndLoss
  period: ReportPeriod
  periodTitle: string
  mobile: boolean
}) {
  const [open, setOpen] = React.useState<Set<PnlKey>>(new Set())
  const [compare, setCompare] = React.useState(false)
  const canCompare = period.range !== null
  const comparing = compare && canCompare
  const comparison: Loader<ProfitAndLossComparison> = useLoad<ProfitAndLossComparison>(
    "REPORTS",
    comparing ? `compare|${periodKey(period)}` : null,
    () => getProfitAndLossComparison(apiRange(period))
  )
  const expenses = useLoad<ExpenseBreakdown[]>("REPORTS", periodKey(period), () => getExpenseBreakdown(apiRange(period)))
  const discounts = useLoad<DiscountReport>("REPORTS", `discounts|${periodKey(period)}`, () => getDiscountReport(apiRange(period)))
  const compared = comparing && comparison.status === "ready" ? comparison.data : null
  const previous = compared?.previous && compared.change ? { pnl: compared.previous, change: compared.change } : null

  const expenseLines: ExpenseLine[] | null = previous
    ? compared!.expense_categories.map((c) => ({
        id: c.category_id,
        name: c.category_name,
        current: c.current,
        previous: c.previous,
        change: c.change,
      }))
    : expenses.status === "ready"
      ? expenses.data.map((c) => ({
          id: c.category_id,
          name: c.category_name,
          current: c.total_amount,
          previous: null,
          change: null,
        }))
      : null
  const reasonKey = (r: { reason_id: number | null; name: string | null }) => r.reason_id ?? `t${r.name ?? ""}`
  /** What opens under each of the two discount lines: its reasons in this period. */
  const reasonLines = (pick: "line_amount" | "order_amount"): ExpenseLine[] | null =>
    discounts.status !== "ready"
      ? null
      : discounts.data.reasons
          .filter((r) => r[pick] !== 0)
          .map((r) => ({ id: reasonKey(r), name: r.name ?? R.noReason, current: r[pick], previous: null, change: null }))
  /** While comparing: line and order discounts together, by reason, next to the previous period (the API's list). */
  const reasonsCompared: ExpenseLine[] | null = previous
    ? compared!.discount_reasons.map((r) => ({
        id: reasonKey(r),
        name: r.name ?? R.noReason,
        current: r.current,
        previous: r.previous,
        change: r.change,
      }))
    : null
  const partsOf = (key: PnlKey): ExpenseLine[] | null =>
    key === "operating_expenses"
      ? expenseLines
      : key === "customer_line_discounts"
        ? reasonLines("line_amount")
        : key === "customer_order_discounts"
          ? reasonLines("order_amount")
          : null
  const allOpen = open.size === ALL_KEYS.length
  const toggle = (k: PnlKey) =>
    setOpen((s) => {
      const next = new Set(s)
      if (next.has(k)) next.delete(k)
      else next.add(k)
      return next
    })

  const checks = statementChecks(pnl)
  const net = pnl.net_profit
  const netPct = ratioTenths(net, pnl.total_revenue)

  let compareLine: React.ReactNode = null
  if (comparing) {
    if (comparison.status === "loading") compareLine = R.loadingAria
    else if (comparison.status === "error")
      compareLine = (
        <>
          {R.errorTitle}{" "}
          <button type="button" onClick={comparison.retry} className="cursor-pointer font-semibold text-primary">
            {R.retry}
          </button>
        </>
      )
    else if (!previous || !compared?.previous_start || !compared.previous_end) compareLine = R.compareUnavailable
    else {
      const before = rangeLabel(compared.previous_start, compared.previous_end)
      compareLine =
        compared.partial && compared.compared_end && period.range
          ? R.comparePartial(R.rangeText(short(period.range.from), short(compared.compared_end)), before)
          : R.compareCaption(before)
    }
  }

  const statement = (
    <section aria-labelledby="pnl-title" className={cn(cardClass, "min-w-0 grow overflow-hidden")}>
      <div className={cn("flex flex-wrap items-end justify-between gap-x-4 gap-y-1 border-b border-border", mobile ? "px-3.5 py-3" : "px-5 py-4")}>
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 id="pnl-title" className={cn("font-bold text-heading", mobile ? "text-[15px]" : "text-lg")}>
            {R.statementTitle(periodTitle)}
          </h2>
          <span className="text-xs text-text-3">{R.statementCaption(pnl.order_count)}</span>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {canCompare && (
            <label className="flex h-8 cursor-pointer items-center gap-1.5 text-xs font-semibold text-text-2">
              <input
                type="checkbox"
                checked={compare}
                onChange={(e) => setCompare(e.target.checked)}
                className="size-4 cursor-pointer accent-primary"
              />
              {R.compareToggle}
            </label>
          )}
          {!mobile && !previous && <span className="text-xs text-text-3">{R.pctLegend}</span>}
          <button
            type="button"
            onClick={() => setOpen(allOpen ? new Set() : new Set(ALL_KEYS))}
            className="h-8 cursor-pointer rounded-md px-2 text-xs font-semibold text-primary outline-none hover:bg-surface-2 focus-visible:ring-3 focus-visible:ring-ring/30"
          >
            {allOpen ? R.hideAll : R.showAll}
          </button>
        </div>
      </div>

      {compareLine && (
        <p
          role="status"
          className={cn("border-b border-border bg-info-soft text-xs leading-5 text-text-2", mobile ? "px-3.5 py-2" : "px-5 py-2")}
        >
          {compareLine}
        </p>
      )}

      <div className={cn(previous && !mobile && "overflow-x-auto")}>
      <div className={cn(previous && !mobile && "min-w-[860px]")}>
      {previous && !mobile && (
        <div className={cn("grid items-center gap-x-3 border-b border-border px-5 py-1.5 text-[11.5px] font-semibold text-text-3", GRID_COMPARE)}>
          <span />
          <span />
          <span className="text-end">{R.colThisPeriod}</span>
          <span className="text-end">{R.colRevenueShare}</span>
          <span className="text-end">{R.colPreviousPeriod}</span>
          <span className="text-end">{R.colChange}</span>
          <span className="text-end">{R.colChangePct}</span>
        </div>
      )}
      {STATEMENT.map((group) => (
        <div key={group.id} role="group" aria-label={GROUP_TITLES[group.id]}>
          <div className={cn("bg-surface-2/60 text-[11.5px] font-semibold text-text-3", mobile ? "px-3.5 py-1.5" : "px-5 py-1.5")}>
            {GROUP_TITLES[group.id]}
          </div>
          {group.lines.map((line) => (
            <StatementRow
              key={line.key}
              k={line.key}
              role={line.role}
              pnl={pnl}
              previous={previous}
              expenseLines={partsOf(line.key)}
              comparedReasons={line.key === "customer_order_discounts" ? reasonsCompared : null}
              open={open.has(line.key)}
              onToggle={() => toggle(line.key)}
              mobile={mobile}
            />
          ))}
        </div>
      ))}

      <div role="group" aria-label={R.infoTitle} className="border-t border-border">
        <div className={cn("bg-surface-2/60 text-[11.5px] font-semibold text-text-3", mobile ? "px-3.5 py-1.5" : "px-5 py-1.5")}>
          {R.infoTitle}
        </div>
        {STATEMENT_INFO.map((k) => (
          <StatementRow
            key={k}
            k={k}
            role={null}
            pnl={pnl}
            previous={previous}
            expenseLines={null}
            comparedReasons={null}
            open={open.has(k)}
            onToggle={() => toggle(k)}
            mobile={mobile}
          />
        ))}
      </div>
      </div>
      </div>

      <CheckLines
        className={cn("border-t border-border", mobile ? "px-3.5 py-3" : "px-5 py-3")}
        checks={[
          { label: R.checkStatement(PNL_EXPLAIN.total_revenue.label), check: checks[0] },
          { label: R.checkStatement(PNL_EXPLAIN.gross_profit.label), check: checks[1] },
          { label: R.checkStatement(PNL_EXPLAIN.net_profit.label), check: checks[2] },
          { label: R.checkPostageVariance, check: checks[3] },
          { label: R.checkDiscountStatement, check: checks[4] },
          ...(expenseLines
            ? [{ label: R.checkExpenses, check: reconcile(pnl.operating_expenses, expenseLines.map((l) => l.current)) }]
            : []),
          ...(expenseLines && previous
            ? [
                {
                  label: R.checkPrevExpenses,
                  check: reconcile(
                    previous.pnl.operating_expenses,
                    expenseLines.map((l) => l.previous ?? 0)
                  ),
                },
              ]
            : []),
        ]}
      />
    </section>
  )

  const note = (
    <div role="note" className="flex items-start gap-2.5 rounded-xl bg-info-soft px-3.5 py-3 text-[12.5px] leading-[21px] text-text-2">
      <Info className="mt-0.5 size-[18px] shrink-0 text-info" aria-hidden />
      <span>
        {R.scopeNote}
        {previous && ` ${R.compareNote}`}
      </span>
    </div>
  )

  const grossPct = ratioTenths(pnl.gross_profit, pnl.total_revenue)

  if (mobile)
    return (
      <div className="flex flex-col gap-3">
        {statement}
        {note}
      </div>
    )

  // Comparing needs the width: the cards move under the statement.
  return (
    <div className={cn("flex gap-6", previous ? "flex-col" : "items-start")}>
      {statement}
      <aside className={cn("gap-4", previous ? "grid grid-cols-2 xl:grid-cols-3" : "flex w-[320px] shrink-0 flex-col")}>
        <Kpi
          label={R.kpiNet}
          value={net}
          tone={lineSign("total", net).tone}
          caption={netPct == null ? R.nil : R.kpiNetCaption(percentText(netPct))}
        />
        <Kpi
          label={R.kpiGross}
          value={pnl.gross_profit}
          tone="plain"
          caption={grossPct == null ? R.kpiGrossCaption : `${R.kpiNetCaption(percentText(grossPct))} · ${R.kpiGrossCaption}`}
        />
        {note}
      </aside>
    </div>
  )
}

function Kpi({
  label,
  value,
  tone,
  caption,
}: {
  label: string
  value: number
  tone: "profit" | "loss" | "plain"
  caption: string
}) {
  return (
    <div className={cn(cardClass, "flex flex-col gap-1.5 px-5 py-[18px]")}>
      <span className="text-[13px] font-semibold text-text-2">{label}</span>
      <Money
        value={value}
        className={cn("text-[26px] leading-[38px] font-bold", toneText[tone], value === 0 && "text-text-3")}
        unitClassName="text-[13px] text-text-3"
      />
      <span className="text-xs text-text-3">{caption}</span>
    </div>
  )
}

/** A previous period's figures and the API's change (current − previous). */
type Previous = { pnl: ProfitAndLoss; change: ProfitAndLoss }

/** «+» for a rise; a negative number prints its own minus. */
function Rise({ value }: { value: number }) {
  return value > 0 ? (
    <span dir="ltr" className="tabular-nums">
      {PLUS}
    </span>
  ) : null
}

function changePct(change: number, before: number): React.ReactNode {
  const tenths = changeTenths(change, before)
  if (tenths == null) return R.nil
  // One left-to-right run, so «+» sits on the same side as the minus.
  return (
    <span dir="ltr" className="inline-block">
      {tenths > 0 ? "+" : ""}
      {percentText(tenths)}
    </span>
  )
}

/** The previous amount as the statement prints it: a deducted line carries its own sign glyph. */
function PreviousAmount({ role, value }: { role: LineRole | null; value: number }) {
  if (role !== "subtract") return <Money value={value} />
  return (
    <>
      {value !== 0 && <span aria-hidden>{lineSign(role, value).glyph} </span>}
      <Money value={lineAmount(role, value)} />
    </>
  )
}

/** One statement line; `role` null = an information row outside the sums. */
function StatementRow({
  k,
  role,
  pnl,
  previous,
  expenseLines,
  comparedReasons,
  open,
  onToggle,
  mobile,
}: {
  k: PnlKey
  role: LineRole | null
  pnl: ProfitAndLoss
  previous: Previous | null
  /** The parts of the line shown when it opens. */
  expenseLines: ExpenseLine[] | null
  /** Under «تخفیف کل فاکتور» while comparing: both kinds of discount by reason, with the previous period. */
  comparedReasons: ExpenseLine[] | null
  open: boolean
  onToggle: () => void
  mobile: boolean
}) {
  const ex = PNL_EXPLAIN[k]
  const value = pnl[k]
  const label = mobile && ex.short ? ex.short : ex.label
  const sign = role ? lineSign(role, value) : { glyph: "" as const, tone: "plain" as const }
  const shown = role ? lineAmount(role, value) : value
  const tenths = role ? ratioTenths(shown, pnl.total_revenue) : null
  const panelId = `pnl-explain-${k}`
  const isTotal = role === "total"
  const isNet = k === "net_profit"
  const isCount = k === "order_count"
  const share = tenths == null ? (role ? R.nil : "") : percentText(tenths)

  const before = previous ? previous.pnl[k] : null
  const change = previous ? previous.change[k] : null
  const tone = change != null && role ? toneText[changeTone(role, change)] : ""
  // What the change cells print: the change in the same terms as the amounts beside it.
  const delta = change != null && before != null ? shownChange(role, value, before, change) : 0

  const amount = (n: number) => (isCount ? <span className="tabular-nums">{formatNumber(n)}</span> : <Money value={n} />)

  return (
    <div className={cn("border-b border-border last:border-b-0", isTotal && !isNet && "bg-surface-2", isNet && "bg-profit-soft")}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        title={R.explainAria(ex.label)}
        onClick={onToggle}
        className={cn(
          "grid w-full cursor-pointer items-center gap-x-3 text-start outline-none hover:bg-surface-2/70 focus-visible:ring-3 focus-visible:ring-ring/30 focus-visible:ring-inset",
          mobile
            ? "min-h-11 grid-cols-[14px_minmax(0,1fr)_auto] px-3.5 py-2 text-[13px]"
            : cn("min-h-11 px-5 py-2 text-[13.5px]", previous ? GRID_COMPARE : GRID),
          isTotal && "font-bold",
          isNet && !mobile && "min-h-14 text-base font-extrabold"
        )}
      >
        <span className={cn("text-center font-bold", toneText[sign.tone])} aria-hidden>
          {sign.glyph}
        </span>
        <span className="flex min-w-0 flex-col">
          <span className="flex min-w-0 items-center gap-1.5">
            <span className="min-w-0">{label}</span>
            <ChevronDown className={cn("size-3.5 shrink-0 text-text-3 transition-transform", open && "rotate-180")} aria-hidden />
          </span>
          {mobile && isTotal && tenths != null && (
            <span className="text-[11.5px] font-normal text-text-3">{R.kpiNetCaption(percentText(tenths))}</span>
          )}
          {mobile && before != null && change != null && (
            <span className="flex flex-wrap gap-x-2 text-[11.5px] font-normal text-text-3">
              <span>
                {R.colPreviousPeriod}: {isCount ? formatNumber(before) : <PreviousAmount role={role} value={before} />}
              </span>
              <span className={tone}>
                {R.colChange}: <Rise value={delta} />
                {amount(delta)} ({changePct(delta, before)})
              </span>
            </span>
          )}
        </span>
        <span className={cn("text-end whitespace-nowrap", toneText[sign.tone])}>
          {(sign.glyph === "−" || sign.glyph === "+") && (
            <span className="sr-only">{sign.glyph === "+" ? R.signAdd : R.signSub}: </span>
          )}
          {amount(shown)}
        </span>
        {!mobile && <span className="text-end text-[12.5px] font-normal text-text-3 tabular-nums">{share}</span>}
        {!mobile && before != null && change != null && (
          <>
            <span className="text-end font-normal whitespace-nowrap text-text-2">
              {isCount ? formatNumber(before) : <PreviousAmount role={role} value={before} />}
            </span>
            <span className={cn("text-end whitespace-nowrap", tone)}>
              <Rise value={delta} />
              {amount(delta)}
            </span>
            <span className={cn("text-end text-[12.5px] font-normal tabular-nums", tone || "text-text-3")}>
              {changePct(delta, before)}
            </span>
          </>
        )}
      </button>
      <div
        id={panelId}
        hidden={!open}
        className={cn("flex flex-col gap-1.5 text-[12.5px] leading-[21px] text-text-2", mobile ? "px-3.5 pb-3 ps-[38px]" : "px-5 pb-3.5 ps-[46px]")}
      >
        {expenseLines && expenseLines.length > 0 && (
          <ExpenseLines lines={expenseLines} mobile={mobile} label={k === "operating_expenses" ? R.expenseCategoriesTitle : R.colReason} />
        )}
        {comparedReasons && comparedReasons.length > 0 && (
          <>
            <b className="font-semibold text-text-3">{R.reasonsBothTitle}</b>
            <ExpenseLines lines={comparedReasons} mobile={mobile} label={R.reasonsBothTitle} />
          </>
        )}
        <p className="text-heading">{ex.meaning}</p>
        <p>
          <b className="font-semibold text-text-3">{R.howTitle}: </b>
          {ex.how}
        </p>
        {ex.formula && (
          <p>
            <b className="font-semibold text-text-3">{R.formulaTitle}: </b>
            <span dir="ltr" className="inline-block tabular-nums">
              {ex.formula(pnl)}
            </span>
          </p>
        )}
      </div>
    </div>
  )
}

/** The parts of a line, e.g. the operating expenses by category (they add up to the line above; not deducted again). */
function ExpenseLines({ lines, mobile, label }: { lines: ExpenseLine[]; mobile: boolean; label: string }) {
  return (
    <ul aria-label={label} className="mb-1 flex flex-col rounded-lg border border-border bg-card">
      {lines.map((l) => (
        <li key={l.id} className="flex flex-wrap items-baseline justify-between gap-x-4 border-b border-border px-3 py-1.5 last:border-b-0">
          <ItemName className="text-heading">{l.name}</ItemName>
          <span className="flex flex-wrap items-baseline justify-end gap-x-4">
            <Money value={l.current} className="font-semibold" />
            {l.previous != null && l.change != null && (
              <>
                <span className={cn("text-text-3", !mobile && "min-w-[150px] text-end")}>
                  {R.colPreviousPeriod}: <Money value={l.previous} />
                </span>
                <span className={cn(toneText[changeTone("subtract", l.change)], !mobile && "min-w-[130px] text-end")}>
                  {R.colChange}: <Rise value={l.change} />
                  <Money value={l.change} />
                </span>
              </>
            )}
          </span>
        </li>
      ))}
    </ul>
  )
}
