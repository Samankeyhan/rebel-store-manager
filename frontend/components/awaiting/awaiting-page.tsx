"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { CloudOff, Hourglass, PackageCheck, RotateCw } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { Skeleton } from "@/components/ui/skeleton"
import { Segment } from "@/components/common/segment"
import { Money } from "@/components/common/money"
import { Toast } from "@/components/common/toast"
import { AwaitingBadge } from "@/components/common/status"
import { useStoreTimeZone } from "@/components/dashboard/use-dashboard-data"
import { Btn, cardClass } from "@/components/record-sale/primitives"
import { ApiError, getAwaiting, getShoppingList, type AwaitingList, type AwaitingOrder, type ShoppingItem } from "@/lib/api"
import { FULFIL_MAX, keepListed, planFulfil, preselect, toggle, type Selection } from "@/lib/awaiting"
import { formatJalaliDateTime } from "@/lib/jalali"
import { formatNumber, formatQuantity } from "@/lib/persian-numbers"
import { DEFAULT_TZ, storeToday } from "@/lib/store-day"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { A } from "./copy"
import { FulfilDialog } from "./fulfil-dialog"
import { WriteOnly } from "@/components/common/write-only"

type Tab = "orders" | "shopping"
type Load<T> = { status: "loading" } | { status: "error"; code: string } | { status: "ready"; data: T }

const unitName = (unit: string) => (unit === "piece" ? "عدد" : unit)
const errCode = (e: unknown) => (e instanceof ApiError && e.status > 0 ? (e.code ?? `ORDERS_${e.status}`) : "NET_TIMEOUT")

/**
 * «در انتظار متریال» (accounting-rules section 25): the orders recorded and paid whose stock is not taken yet, the
 * oldest-first suggestion of which of them can be sent now, «ساخت و ارسال» for one or several, and the shopping list
 * of what all of them need together.
 */
export function AwaitingPage() {
  useCurrency()
  const mobile = useIsMobile()
  const timeZone = useStoreTimeZone() ?? DEFAULT_TZ
  const [tab, setTab] = React.useState<Tab>("orders")
  const [attempt, setAttempt] = React.useState(0)
  const [orders, setOrders] = React.useState<Load<AwaitingList>>({ status: "loading" })
  const [shopping, setShopping] = React.useState<Load<ShoppingItem[]>>({ status: "loading" })
  const [selected, setSelected] = React.useState<Selection>(new Set())
  const [dialog, setDialog] = React.useState(false)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])
  const retry = () => setAttempt((a) => a + 1)

  React.useEffect(() => {
    let cancelled = false
    getAwaiting().then(
      (data) => {
        if (cancelled) return
        setOrders({ status: "ready", data })
        // The oldest-first suggestion is ticked; a refresh keeps the owner's own ticks that still hold.
        setSelected((prev) => (prev.size === 0 ? preselect(data.orders) : keepListed(prev, data.orders)))
      },
      (e: unknown) => !cancelled && setOrders({ status: "error", code: errCode(e) })
    )
    getShoppingList().then(
      (list) => !cancelled && setShopping({ status: "ready", data: list.items }),
      (e: unknown) => !cancelled && setShopping({ status: "error", code: errCode(e) })
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  const rows = React.useMemo(() => (orders.status === "ready" ? orders.data.orders : []), [orders])
  const plan = React.useMemo(() => planFulfil(rows, selected), [rows, selected])
  const today = storeToday(new Date(), timeZone)

  const tabs = [
    ["orders", A.tabOrders],
    ["shopping", A.tabShopping],
  ] as const

  return (
    <div className="flex flex-col gap-4">
      <p className="text-[13px] text-text-3">{A.pageSubtitle}</p>
      {orders.status === "ready" && <Summary data={orders.data} timeZone={timeZone} />}
      <Segment value={tab} options={tabs} onChange={setTab} label={A.pageTitle} mobile={mobile} className="w-full sm:w-fit" />

      {tab === "orders" && (
        <OrdersTab
          load={orders}
          rows={rows}
          selected={selected}
          plan={plan}
          timeZone={timeZone}
          onToggle={(id) => setSelected((s) => toggle(s, id))}
          onSuggest={() => setSelected(preselect(rows))}
          onClear={() => setSelected(new Set())}
          onFulfil={() => setDialog(true)}
          onRetry={retry}
          mobile={mobile}
        />
      )}
      {tab === "shopping" && <ShoppingTab load={shopping} onRetry={retry} />}

      <FulfilDialog
        open={dialog && plan.chosen.length > 0}
        onOpenChange={setDialog}
        orders={plan.chosen}
        today={today}
        mobile={mobile}
        onDone={(result) => {
          setDialog(false)
          setToast(A.doneToast(result.count))
          setSelected(new Set())
          retry()
        }}
      />
      {toast && <Toast title={toast} onClose={closeToast} closeLabel="بستن" />}
    </div>
  )
}

function Summary({ data, timeZone }: { data: AwaitingList; timeZone: string }) {
  const { summary } = data
  const count = summary.count
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
      <Tile label={A.summaryCount} value={formatNumber(count)} />
      <Tile
        label={A.summaryOldest}
        value={summary.oldest_order_date ? formatJalaliDateTime(summary.oldest_order_date, timeZone) : "—"}
      />
      <Tile label={A.summaryHeld} value={<Money value={summary.money_held} />} note={A.summaryHeldNote} />
    </div>
  )
}

function Tile({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className={cn(cardClass, "flex flex-col gap-1 px-4 py-3")}>
      <span className="text-xs text-text-3">{label}</span>
      <b className="text-lg tabular-nums text-heading">{value}</b>
      {note && <span className="text-[11px] leading-[18px] text-text-3">{note}</span>}
    </div>
  )
}

function OrdersTab({
  load,
  rows,
  selected,
  plan,
  timeZone,
  onToggle,
  onSuggest,
  onClear,
  onFulfil,
  onRetry,
  mobile,
}: {
  load: Load<AwaitingList>
  rows: AwaitingOrder[]
  selected: Selection
  plan: ReturnType<typeof planFulfil>
  timeZone: string
  onToggle: (id: number) => void
  onSuggest: () => void
  onClear: () => void
  onFulfil: () => void
  onRetry: () => void
  mobile: boolean
}) {
  if (load.status === "loading") return <ListSkeleton />
  if (load.status === "error") return <ErrorBox code={load.code} onRetry={onRetry} />
  if (rows.length === 0) {
    return (
      <section className={cn(cardClass, "flex flex-col items-center gap-2 px-6 py-14 text-center")}>
        <Hourglass className="size-7 text-text-3" aria-hidden />
        <div className="text-[15px] font-bold text-heading">{A.empty}</div>
        <div className="max-w-[380px] text-[13px] text-text-3">{A.emptyBody}</div>
      </section>
    )
  }
  return (
    <div className="flex flex-col gap-3">
      <WriteOnly>
        <p className="text-xs text-text-3">{A.suggestionNote}</p>
      </WriteOnly>
      <WriteOnly>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] font-medium tabular-nums">{A.selectedCount(selected.size)}</span>
          <Btn size="sm" onClick={onSuggest}>
            {A.selectAll}
          </Btn>
          <Btn size="sm" variant="ghost" onClick={onClear} disabled={selected.size === 0}>
            {A.selectNone}
          </Btn>
        </div>
      </WriteOnly>
      {plan.unsuggested.length > 0 && <p className="text-xs text-warn">{A.unsuggested(plan.unsuggested.length)}</p>}
      {plan.tooMany && <p className="text-xs text-loss">{A.tooMany(FULFIL_MAX)}</p>}
      <ul className="flex flex-col gap-2.5">
        {rows.map((o) => (
          <OrderRow key={o.id} o={o} on={selected.has(o.id)} timeZone={timeZone} onToggle={() => onToggle(o.id)} />
        ))}
      </ul>
      <WriteOnly>
        <div className={cn("flex gap-2", mobile ? "sticky bottom-3 z-10" : "")}>
          <Btn
            variant="primary"
            size={mobile ? "lg" : "md"}
            className={mobile ? "w-full shadow-lg" : undefined}
            disabled={!plan.canRun}
            onClick={onFulfil}
          >
            <PackageCheck className="size-4" />
            {plan.chosen.length > 0 ? A.fulfilSelected(plan.chosen.length) : A.fulfil}
          </Btn>
        </div>
      </WriteOnly>
    </div>
  )
}

function OrderRow({ o, on, timeZone, onToggle }: { o: AwaitingOrder; on: boolean; timeZone: string; onToggle: () => void }) {
  const fits = o.fifo_fulfillable === 1
  return (
    <li className={cn(cardClass, "flex gap-3 px-3.5 py-3", on && "border-heading")}>
      <WriteOnly>
        <input
          type="checkbox"
          checked={on}
          onChange={onToggle}
          aria-label={`${A.fulfil} ${o.invoice_number ?? ""}`}
          className="mt-1 size-5 shrink-0 cursor-pointer accent-primary"
        />
      </WriteOnly>
      <div className="flex min-w-0 grow flex-col gap-1.5">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link href={`/orders/view/?id=${o.id}`} dir="ltr" className="font-mono text-sm font-semibold text-heading underline">
            {o.invoice_number}
          </Link>
          <AwaitingBadge />
          {o.problem != null ? (
            <span className="rounded-full bg-loss-soft px-2.5 py-0.5 text-xs font-semibold text-loss">{A.cannotSend}</span>
          ) : fits ? (
            <span className="rounded-full bg-profit-soft px-2.5 py-0.5 text-xs font-semibold text-profit">{A.canSend}</span>
          ) : (
            <span className="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs font-semibold text-warn">{A.cannotSend}</span>
          )}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-text-2 tabular-nums">
          {o.customer_name && <ItemName>{o.customer_name}</ItemName>}
          <span>{formatJalaliDateTime(o.sale_moment, timeZone)}</span>
          <span>
            {A.daysWaiting}: {A.days(o.days_waiting)}
          </span>
          <Money value={o.customer_total} />
        </div>
        <ul className="flex flex-col text-[13px]">
          {o.items.map((i) => (
            <li key={i.product_id} className="flex gap-1.5">
              <ItemName>{i.name}</ItemName>
              <span className="shrink-0 text-text-3 tabular-nums">× {formatNumber(i.quantity)}</span>
            </li>
          ))}
        </ul>
        {o.shortages_alone.length > 0 && (
          <div className="text-xs text-text-2">
            <b>{A.shortOf}: </b>
            <span className="tabular-nums">
              {o.shortages_alone.map((s) => A.missingRow(s.item_name, s.missing, s.unit)).join("، ")}
            </span>
          </div>
        )}
        {o.problem === "PRODUCT_NO_UNIT_COST" && <p className="text-xs text-loss">{A.problemNoCost}</p>}
        {o.problem === "PRODUCT_NO_RECIPE" && <p className="text-xs text-loss">{A.problemNoRecipe}</p>}
      </div>
    </li>
  )
}

function ShoppingTab({ load, onRetry }: { load: Load<ShoppingItem[]>; onRetry: () => void }) {
  if (load.status === "loading") return <ListSkeleton />
  if (load.status === "error") return <ErrorBox code={load.code} onRetry={onRetry} />
  if (load.data.length === 0) {
    return <section className={cn(cardClass, "px-6 py-12 text-center text-[13px] text-text-3")}>{A.shopEmpty}</section>
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-text-3">{A.shopNote}</p>
      <ul className="flex flex-col gap-2.5">
        {load.data.map((i) => (
          <li key={`${i.item_type}:${i.item_id}`} className={cn(cardClass, "flex flex-col gap-2 px-3.5 py-3")}>
            <div className="flex flex-wrap items-center gap-2">
              <b className="min-w-0 text-sm text-heading"><ItemName>{i.item_name}</ItemName></b>
              <span className="rounded-md border border-border px-1.5 text-[11px] text-text-3">
                {i.item_type === "PRODUCT" ? A.shopKindProduct : A.shopKindMaterial}
              </span>
              {i.no_cost && <span className="rounded-full bg-loss-soft px-2 py-0.5 text-[11px] font-semibold text-loss">{A.shopNoCost}</span>}
              {i.to_buy <= 0 && i.to_min <= 0 && <span className="text-xs text-profit">{A.shopCovered}</span>}
            </div>
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[13px] sm:grid-cols-4">
              <Cell label={A.shopNeeded} value={`${formatQuantity(i.needed)} ${unitName(i.unit)}`} />
              <Cell label={A.shopInStock} value={`${formatQuantity(i.in_stock)} ${unitName(i.unit)}`} />
              <Cell label={A.shopToBuy} value={`${formatQuantity(i.to_buy)} ${unitName(i.unit)}`} strong={i.to_buy > 0} />
              <Cell
                label={A.shopToMin}
                value={`${formatQuantity(i.to_min)} ${unitName(i.unit)}`}
                note={i.min_stock != null ? A.shopMin(i.min_stock) : undefined}
              />
            </dl>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-text-2">
              <span className="text-text-3">{A.shopOrders}:</span>
              {i.orders.map((o) => (
                <Link key={o.order_id} href={`/orders/view/?id=${o.order_id}`} dir="ltr" className="font-mono underline">
                  {o.invoice_number} <span className="text-text-3">× {formatQuantity(o.quantity)}</span>
                </Link>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Cell({ label, value, strong, note }: { label: string; value: string; strong?: boolean; note?: string }) {
  return (
    <div className="flex flex-col">
      <dt className="text-[11px] text-text-3">{label}</dt>
      <dd className={cn("tabular-nums", strong && "font-bold text-loss")}>{value}</dd>
      {note && <span className="text-[11px] text-text-3 tabular-nums">{note}</span>}
    </div>
  )
}

function ListSkeleton() {
  return (
    <div aria-busy="true" className="flex flex-col gap-2.5">
      {Array.from({ length: 4 }, (_, i) => (
        <Skeleton key={i} className="h-[96px] rounded-xl bg-surface-2" />
      ))}
    </div>
  )
}

function ErrorBox({ code, onRetry }: { code: string; onRetry: () => void }) {
  return (
    <section role="alert" className={cn(cardClass, "flex flex-col items-center gap-2.5 px-6 py-12 text-center")}>
      <div className="flex size-12 items-center justify-center rounded-2xl bg-loss-soft text-loss">
        <CloudOff className="size-6" aria-hidden />
      </div>
      <div className="text-[15px] font-bold text-heading">{A.loadError}</div>
      <Btn onClick={onRetry}>
        <RotateCw className="size-4" />
        {A.retry}
      </Btn>
      <span dir="ltr" className="font-mono text-xs text-text-3">
        {code}
      </span>
    </section>
  )
}
