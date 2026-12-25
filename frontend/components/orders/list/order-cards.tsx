"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { Filter } from "lucide-react"
import { ChannelBadge } from "@/components/common/status"
import { OrderStatusBadge } from "@/components/consignment/order-status"
import { Btn, cardClass } from "@/components/record-sale/primitives"
import type { OrderListItem } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { pageState, type Selection } from "@/lib/order-bulk"
import { Money } from "@/components/common/money"
import { cn } from "@/lib/utils"
import { L } from "../copy"
import { profitView } from "../order-figures"
import { ProfitFigure } from "../profit"
import { orderHref, pageTotals } from "./orders-table"
import { PageSizePicker } from "./page-size-picker"
import { WriteOnly } from "@/components/common/write-only"

/** Mobile list: one card per order (the whole card is the link), load-more paging. */
export function OrderCards({
  rows,
  timeZone,
  resetKey,
  pageSize,
  onPageSize,
  onClearFilters,
  selected,
  onToggle,
  onTogglePage,
}: {
  rows: OrderListItem[]
  timeZone: string
  /** Changes whenever the filters do, which resets the load-more count. */
  resetKey: string
  /** The first cards shown and the «load more» step. */
  pageSize: number
  onPageSize: (size: number) => void
  onClearFilters: () => void
  /** The ticked orders (all pages); «انتخاب همه» ticks the cards shown. */
  selected: Selection
  onToggle: (id: number) => void
  onTogglePage: (ids: number[], on: boolean) => void
}) {
  const [shown, setShown] = React.useState({ key: resetKey, count: pageSize })
  const count = shown.key === resetKey ? shown.count : pageSize
  const visible = rows.slice(0, count)
  const remaining = rows.length - visible.length
  const totals = pageTotals(rows)
  const shownIds = visible.map((o) => o.id)
  const shownState = pageState(selected, shownIds)

  if (rows.length === 0) {
    return (
      <section className={cn(cardClass, "flex flex-col items-center gap-2.5 px-5 py-12 text-center")}>
        <div className="mb-1 flex size-14 items-center justify-center rounded-2xl bg-surface-2 text-text-3">
          <Filter className="size-6" aria-hidden />
        </div>
        <div className="text-[15px] font-bold text-heading">{L.filteredEmptyTitle}</div>
        <div className="text-[13px] text-text-3">{L.filteredEmptyBody}</div>
        <Btn className="h-11" onClick={onClearFilters}>
          {L.filteredEmptyAction}
        </Btn>
      </section>
    )
  }

  return (
    <>
      <div className="flex items-baseline justify-between text-[13px]">
        <span className="text-text-3">{L.mobileCount(rows.length)}</span>
        <span>
          {L.salesTotal}{" "}
          <b>
            <Money value={totals.sales} />
          </b>
        </span>
      </div>
      <WriteOnly>
        <label className="flex h-9 cursor-pointer items-center gap-2.5 text-[13px] text-text-2">
          <input
            type="checkbox"
            checked={shownState === "all"}
            ref={(el) => {
              if (el) el.indeterminate = shownState === "some"
            }}
            onChange={() => onTogglePage(shownIds, shownState !== "all")}
            className="size-5 cursor-pointer accent-primary"
          />
          {L.selectShownMobile}
        </label>
      </WriteOnly>
      {visible.map((o) => (
        <div key={o.id} className="flex items-stretch gap-2">
          <WriteOnly>
            <label className="flex w-9 shrink-0 cursor-pointer items-center justify-center">
              <input
                type="checkbox"
                aria-label={L.selectRow(o.invoice_number ?? `#${o.id}`)}
                checked={selected.has(o.id)}
                onChange={() => onToggle(o.id)}
                className="size-5 cursor-pointer accent-primary"
              />
            </label>
          </WriteOnly>
          <Link
            href={orderHref(o.id)}
            className={cn(
              cardClass,
              "flex min-w-0 grow flex-col gap-1.5 px-3.5 py-3 text-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/30",
              o.status === "VOIDED" && "text-text-3 opacity-75",
              selected.has(o.id) && "border-heading"
            )}
          >
            <span className="flex items-center justify-between gap-2">
              <span dir="ltr" className="font-mono text-[12.5px] font-semibold text-heading">
                {o.invoice_number}
              </span>
              <OrderStatusBadge order={o} />
            </span>
            <span className="flex items-center justify-between gap-2 text-[13px]">
              <span className="flex min-w-0 items-center gap-2">
                <ChannelBadge channel={o.channel} />
                {o.payment_method_name && (
                  <span className="max-w-[96px] shrink-0 rounded-md bg-surface-2 px-1.5 py-0.5 text-[11px] text-text-2">
                    <ItemName truncate>{o.payment_method_name}</ItemName>
                  </span>
                )}
                <ItemName>{o.customer_name || "—"}</ItemName>
              </span>
              <b>
                <Money value={o.customer_total} />
              </b>
            </span>
            <span className="flex items-start justify-between gap-2 text-xs">
              <span className="text-text-3 tabular-nums">{formatJalaliDateTime(o.order_date, timeZone)}</span>
              <ProfitFigure view={profitView(o.status, o.profit, o)} prefix={L.mobileProfit("")} className="text-end" />
            </span>
          </Link>
        </div>
      ))}
      {remaining > 0 && (
        <Btn className="h-11 w-full" onClick={() => setShown({ key: resetKey, count: count + pageSize })}>
          {L.mobileMore(Math.min(pageSize, remaining))}
        </Btn>
      )}
      <PageSizePicker value={pageSize} onChange={onPageSize} mobile />
    </>
  )
}
