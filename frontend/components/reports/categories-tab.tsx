"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { ChevronDown, FolderOpen } from "lucide-react"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Segment } from "@/components/common/segment"
import { useLoad, type Loader } from "@/components/dashboard/use-dashboard-data"
import { cardClass } from "@/components/record-sale/primitives"
import { getCategoryReport, type CategoryNode, type CategoryReport, type ProfitAndLoss } from "@/lib/api"
import { formatNumber } from "@/lib/persian-numbers"
import { apiRange, periodKey, type ReportPeriod } from "@/lib/report-period"
import { percentText, ratioTenths, reconcile, sortCategories, type CategorySort } from "@/lib/reports"
import { cn } from "@/lib/utils"
import { CheckLines, pnlChecks } from "./check-line"
import { R } from "./copy"
import { ReportNote } from "./report-bits"

type Figures = CategoryReport["total"]

type Row = {
  key: string
  /** 0 = category, 1 = subcategory or a product on a category, 2 = product of a subcategory. */
  level: number
  name: string
  figures: Figures
  /** null for a product row. */
  open: boolean | null
  inactive: boolean
}

const profitTone = (v: number) => (v > 0 ? "text-profit" : v < 0 ? "text-loss" : "text-text-3")
const indent = ["", "ps-6", "ps-12"] as const

function margin(f: Figures): string {
  const t = ratioTenths(f.total_profit, f.total_revenue)
  return t == null ? R.nil : percentText(t)
}

/** The tree as the visible rows: an open category shows its subcategories, then its own products. */
function visibleRows(nodes: readonly CategoryNode[], open: ReadonlySet<string>, level = 0): Row[] {
  return nodes.flatMap((node) => {
    const key = `c${node.category_id}`
    const isOpen = open.has(key)
    const row: Row = { key, level, name: node.name, figures: node, open: isOpen, inactive: node.is_active === 0 }
    if (!isOpen) return [row]
    return [
      row,
      ...visibleRows(node.subcategories, open, level + 1),
      ...node.products.map(
        (p): Row => ({
          key: `p${p.product_id}`,
          level: level + 1,
          name: p.product_name,
          figures: p,
          open: null,
          inactive: false,
        })
      ),
    ]
  })
}

function Consignment({ figures }: { figures: Figures }) {
  if (figures.consignment_units === 0) return <span className="text-text-3">{R.nil}</span>
  return (
    <span className="inline-flex flex-col items-end">
      <Money value={figures.consignment_revenue} />
      <span className="text-[11.5px] text-text-3">{R.consignmentUnits(figures.consignment_units)}</span>
    </span>
  )
}

function Name({ row, onToggle }: { row: Row; onToggle: (key: string) => void }) {
  const label = (
    <>
      <ItemName>{row.name}</ItemName>
      {row.inactive && <span className="text-[11px] font-normal text-text-3">({R.inactiveCategory})</span>}
    </>
  )
  if (row.open === null) return <span className={cn("flex min-w-0 items-center gap-1.5 ps-5 text-text-2", indent[row.level])}>{label}</span>
  return (
    <button
      type="button"
      aria-expanded={row.open}
      aria-label={row.open ? R.collapseRow(row.name) : R.expandRow(row.name)}
      onClick={() => onToggle(row.key)}
      className={cn(
        "flex min-h-8 min-w-0 cursor-pointer items-center gap-1.5 rounded-md text-start font-semibold outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30",
        indent[row.level]
      )}
    >
      <ChevronDown className={cn("size-3.5 shrink-0 text-text-3 transition-transform", !row.open && "rotate-90")} aria-hidden />
      {label}
    </button>
  )
}

/**
 * «دسته‌ها»: GET /reports/categories for the period. Category → subcategory →
 * product, largest revenue or profit first. Every figure, the total row
 * included, is the API's; the total is checked against the P&L's product
 * lines (accounting-rules §9).
 */
export function CategoriesTab({
  period,
  pnl,
  mobile,
}: {
  period: ReportPeriod
  pnl: Loader<ProfitAndLoss>
  mobile: boolean
}) {
  const report = useLoad<CategoryReport>("REPORTS", periodKey(period), () => getCategoryReport(apiRange(period)))
  const [sort, setSort] = React.useState<CategorySort>("revenue")
  const [open, setOpen] = React.useState<ReadonlySet<string>>(new Set())

  if (report.status === "loading") return <LoadingBlock mobile={mobile} label={R.loadingAria} />
  if (report.status === "error")
    return <ErrorBlock title={R.errorTitle} body={R.errorBody} retry={R.retry} onRetry={report.retry} mobile={mobile} />

  const { categories, total: sums } = report.data
  const checks = pnlChecks(pnl, (p) => [
    { label: R.checkCategoriesRevenue, check: reconcile(p.items_revenue, categories.map((c) => c.total_revenue)) },
    { label: R.checkCategoriesCost, check: reconcile(p.cogs, categories.map((c) => c.total_cost)) },
    {
      label: R.checkCategoriesConsignment,
      check: reconcile(p.consignment_revenue, categories.map((c) => c.consignment_revenue)),
    },
  ])

  if (categories.length === 0)
    return (
      <div className="flex flex-col gap-3">
        <StateShell icon={FolderOpen} mobile={mobile} title={R.categoriesEmptyTitle} body={R.categoriesEmptyBody} />
        <CheckLines checks={checks} />
      </div>
    )

  const rows = visibleRows(sortCategories(categories, sort), open)
  const toggle = (key: string) =>
    setOpen((s) => {
      const next = new Set(s)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  const body = mobile ? (
    <ul aria-label={R.categoriesAria} className="flex flex-col gap-2">
      {rows.map((row) => (
        <li
          key={row.key}
          className={cn(cardClass, "flex flex-col gap-1.5 px-3.5 py-3 text-[13px]", row.level === 1 && "ms-3", row.level === 2 && "ms-6")}
        >
          <span className="flex items-start justify-between gap-2">
            <Name row={{ ...row, level: 0 }} onToggle={toggle} />
            <Money value={row.figures.total_profit} className={cn("shrink-0 font-bold", profitTone(row.figures.total_profit))} />
          </span>
          <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-text-3">
            <span>
              {R.sortLabels.units}: <span className="tabular-nums text-text-2">{formatNumber(row.figures.units_sold)}</span>
            </span>
            <span>
              {R.sortLabels.revenue}: <Money value={row.figures.total_revenue} className="text-text-2" />
            </span>
            <span>
              {R.sortLabels.cost}: <Money value={row.figures.total_cost} className="text-text-2" />
            </span>
            <span>
              {R.colMargin}: <span className="tabular-nums text-text-2">{margin(row.figures)}</span>
            </span>
            {row.figures.consignment_units > 0 && (
              <span>
                {R.colConsignment}: <Money value={row.figures.consignment_revenue} className="text-text-2" /> ·{" "}
                {R.consignmentUnits(row.figures.consignment_units)}
              </span>
            )}
          </span>
        </li>
      ))}
      <li className={cn(cardClass, "flex flex-col gap-1 bg-surface-2 px-3.5 py-3 text-[13px]")}>
        <span className="flex items-center justify-between gap-2 font-bold">
          {R.total}
          <Money value={sums.total_profit} className={profitTone(sums.total_profit)} />
        </span>
        <span className="flex flex-wrap gap-x-3 text-xs text-text-3">
          <span>
            {R.sortLabels.units}: <span className="tabular-nums">{formatNumber(sums.units_sold)}</span>{/* qty */}
          </span>
          <span>
            {R.sortLabels.revenue}: <Money value={sums.total_revenue} />
          </span>
          <span>
            {R.sortLabels.cost}: <Money value={sums.total_cost} />
          </span>
          <span>
            {R.colMargin}: <span className="tabular-nums">{margin(sums)}</span>
          </span>
          <span>
            {R.colConsignment}: <Money value={sums.consignment_revenue} />
          </span>
        </span>
      </li>
    </ul>
  ) : (
    <section aria-label={R.categoriesAria} className={cn(cardClass, "overflow-hidden")}>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-[13.5px]">
          <thead>
            <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:whitespace-nowrap">
              <th scope="col" className="w-full text-start">
                {R.colCategoryName}
              </th>
              <th scope="col" className="text-end">
                {R.colUnits}
              </th>
              <th scope="col" className="text-end">
                {R.colRevenue}
              </th>
              <th scope="col" className="text-end">
                {R.colCost}
              </th>
              <th scope="col" className="text-end">
                {R.colProfit}
              </th>
              <th scope="col" className="text-end">
                {R.colMargin}
              </th>
              <th scope="col" className="text-end">
                {R.colConsignment}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.key}
                className="hover:[&>td]:bg-surface-2 [&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap"
              >
                <td>
                  <Name row={row} onToggle={toggle} />
                </td>
                <td className="text-end tabular-nums">{formatNumber(row.figures.units_sold)}</td>
                <td className="text-end">
                  <Money value={row.figures.total_revenue} />
                </td>
                <td className="text-end text-text-2">
                  <Money value={row.figures.total_cost} />
                </td>
                <td className={cn("text-end font-bold", profitTone(row.figures.total_profit))}>
                  <Money value={row.figures.total_profit} />
                </td>
                <td className="text-end text-text-2 tabular-nums">{margin(row.figures)}</td>
                <td className="text-end text-text-2">
                  <Consignment figures={row.figures} />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="font-bold [&>td]:h-12 [&>td]:bg-surface-2 [&>td]:px-4 [&>td]:whitespace-nowrap">
              <td>{R.total}</td>
              <td className="text-end tabular-nums">{formatNumber(sums.units_sold)}</td>{/* qty */}
              <td className="text-end">
                <Money value={sums.total_revenue} />
              </td>
              <td className="text-end">
                <Money value={sums.total_cost} />
              </td>
              <td className={cn("text-end", profitTone(sums.total_profit))}>
                <Money value={sums.total_profit} />
              </td>
              <td className="text-end tabular-nums">{margin(sums)}</td>
              <td className="text-end">
                <Consignment figures={sums} />
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  )

  return (
    <div className="flex flex-col gap-3">
      <div className={cn("flex items-center gap-2", mobile && "justify-between")}>
        <span className="text-[13px] text-text-3">{R.sortCategoriesBy}</span>
        <Segment<CategorySort>
          value={sort}
          options={[
            ["revenue", R.sortLabels.revenue],
            ["profit", R.sortLabels.profit],
          ]}
          onChange={setSort}
          label={R.sortCategoriesBy}
          mobile={mobile}
        />
      </div>
      {body}
      <CheckLines checks={checks} />
      <ReportNote>
        {R.categoriesNotes.map((note) => (
          <p key={note}>{note}</p>
        ))}
      </ReportNote>
    </div>
  )
}
