"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { ChevronDown, Plus, Search, X } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ORDER_STATUS_IDS } from "@/components/common/status"
import { channelName, ORDER_CHANNEL_IDS } from "@/components/record-sale/copy"
import { Toast } from "@/components/common/toast"
import { Alert, Btn, btnClass } from "@/components/record-sale/primitives"
import { Segment } from "@/components/common/segment"
import { ApiError, bulkUpdateOrderStatus, listOrders, listPaymentMethods, type OrderListItem, type PaymentMethod } from "@/lib/api"
import { bulkBody, ineligibleCount, planBulk, setIds, toggleId, type Selection } from "@/lib/order-bulk"
import { listedUnder } from "@/lib/order-correction"
import { useStoreTimeZone } from "@/components/dashboard/use-dashboard-data"
import { last30Range } from "@/lib/default-range"
import { isoToDate, wholeMonthLabel, type IsoRange } from "@/lib/jalali"
import { storeToday } from "@/lib/store-day"
import { pageCountFor, readPageSize, DEFAULT_PAGE_SIZE } from "@/lib/page-size"
import { toLatinDigits } from "@/lib/persian-numbers"
import { cn } from "@/lib/utils"
import { L } from "../copy"
import { LIST_QUERY_KEY, matchesSearch } from "../order-figures"
import { DateRangePopover } from "./date-range-popover"
import { BulkBar, BulkConfirm } from "./bulk-bar"
import { MobileFilterSheet, MobileFilterChips } from "./mobile-filters"
import { OrderCards } from "./order-cards"
import { OrdersTable } from "./orders-table"
import { EmptyState, ErrorState, LoadingState } from "./states"
import { useCurrency } from "@/lib/use-currency"
import { WriteOnly } from "@/components/common/write-only"

const NO_SELECTION: Selection = new Set<number>()
const ISO_RE = /^\d{4}-\d{2}-\d{2}$/
/** Store time zone (accounting-rules header) until /settings answers. */
const DEFAULT_TZ = "Asia/Tehran"

export const SETTLEMENT_FILTERS = ["", "pending", "settled"] as const
export type SettlementFilter = (typeof SETTLEMENT_FILTERS)[number]

export type Filters = {
  status: string
  channel: string
  /** A payment method id ("" = all). Filtered by the API. */
  method: string
  /** "pending" = paid, has a method, not yet settled; "settled" = in a settlement. Filtered by the API. */
  settlement: SettlementFilter
  /** Only the orders waiting for materials (accounting-rules section 25). Filtered here. */
  awaiting: boolean
  range: IsoRange
  q: string
  page: number
  /** Rows per page (lib/page-size.ts). */
  size: number
}

function readFilters(params: URLSearchParams, defaultRange: IsoRange): Filters {
  const status = params.get("status") ?? ""
  const channel = params.get("channel") ?? ""
  const method = params.get("method") ?? ""
  const settlement = params.get("settlement") ?? ""
  const from = params.get("from") ?? ""
  const to = params.get("to") ?? ""
  const page = Number(params.get("page") ?? 1)
  const validRange = ISO_RE.test(from) && ISO_RE.test(to) && from <= to
  return {
    status: (ORDER_STATUS_IDS as readonly string[]).includes(status) ? status : "",
    channel: (ORDER_CHANNEL_IDS as readonly string[]).includes(channel) ? channel : "",
    method: /^\d+$/.test(method) ? method : "",
    settlement: (SETTLEMENT_FILTERS as readonly string[]).includes(settlement) ? (settlement as SettlementFilter) : "",
    awaiting: params.get("awaiting") === "1",
    range: validRange ? { from, to } : defaultRange,
    q: params.get("q") ?? "",
    page: Number.isInteger(page) && page > 0 ? page : 1,
    size: readPageSize(params.get("size")),
  }
}

type Load =
  | { status: "loading" }
  | { status: "error"; code: string }
  | { status: "ready"; rows: OrderListItem[]; storeHasOrders: boolean }

function errorCode(error: unknown): string {
  return error instanceof ApiError && error.status > 0 ? (error.code ?? `ORDERS_${error.status}`) : "NET_TIMEOUT"
}

export function OrdersList() {
  // Re-render the whole screen when the display currency switches (lib/money.ts).
  useCurrency()
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const mobile = useIsMobile()
  const [sheetOpen, setSheetOpen] = React.useState(false)
  // The default period is the last 30 days of the store's day (settings.timezone).
  const storeTimeZone = useStoreTimeZone()
  const [now] = React.useState(() => new Date())
  const todayIso = React.useMemo(() => storeToday(now, storeTimeZone ?? DEFAULT_TZ), [now, storeTimeZone])
  const today = React.useMemo(() => isoToDate(todayIso), [todayIso])
  const defaultRange = React.useMemo(() => last30Range(todayIso), [todayIso])
  const filters = readFilters(new URLSearchParams(params.toString()), defaultRange)

  // Filters live in the URL so they survive opening an order and coming back.
  const setFilters = React.useCallback(
    (patch: Partial<Filters>) => {
      const next = { ...readFilters(new URLSearchParams(window.location.search), defaultRange), page: 1, ...patch }
      const qs = new URLSearchParams()
      if (next.status) qs.set("status", next.status)
      if (next.channel) qs.set("channel", next.channel)
      if (next.method) qs.set("method", next.method)
      if (next.settlement) qs.set("settlement", next.settlement)
      if (next.awaiting) qs.set("awaiting", "1")
      if (next.range.from !== defaultRange.from || next.range.to !== defaultRange.to) {
        qs.set("from", next.range.from)
        qs.set("to", next.range.to)
      }
      if (next.q) qs.set("q", next.q)
      if (next.page > 1) qs.set("page", String(next.page))
      if (next.size !== DEFAULT_PAGE_SIZE) qs.set("size", String(next.size))
      const query = qs.toString()
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false })
    },
    [router, pathname, defaultRange]
  )

  // The page size is not a filter: clearing the filters keeps it.
  const clearFilters = () => {
    setSearch("")
    router.replace(filters.size === DEFAULT_PAGE_SIZE ? pathname : `${pathname}?size=${filters.size}`, { scroll: false })
  }

  const queryString = params.toString()
  React.useEffect(() => {
    try {
      window.sessionStorage.setItem(LIST_QUERY_KEY, queryString)
    } catch {
      // Storage unavailable (private mode): the crumb just opens the plain list.
    }
  }, [queryString])

  // Search is typed locally and pushed to the URL after a short pause.
  const [search, setSearch] = React.useState(filters.q)
  React.useEffect(() => {
    if (search === filters.q) return
    const t = window.setTimeout(() => setFilters({ q: search }), 250)
    return () => window.clearTimeout(t)
  }, [search, filters.q, setFilters])

  const timeZone = storeTimeZone ?? DEFAULT_TZ

  // Payment methods name the filter's options (inactive ones too: old orders use them).
  const [methods, setMethods] = React.useState<PaymentMethod[]>([])
  React.useEffect(() => {
    listPaymentMethods(true).then(setMethods, () => {})
  }, [])

  // Status, search and paging are client-side over the rows for the current
  // channel + date range + payment method + settlement state (GET /orders has
  // no search or paging).
  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  const fetchKey = `${filters.channel}|${filters.range.from}|${filters.range.to}|${filters.method}|${filters.settlement}|${attempt}`
  const [loadedKey, setLoadedKey] = React.useState<string | null>(null)
  if (loadedKey !== fetchKey && load.status !== "loading") {
    // A new fetch is starting: show the loading state instead of stale rows.
    setLoad({ status: "loading" })
  }
  React.useEffect(() => {
    let cancelled = false
    const [channel, from, to, method, settlement] = fetchKey.split("|")
    ;(async () => {
      try {
        const rows = await listOrders({
          channel: channel || null,
          start_date: from,
          end_date: to,
          payment_method_id: method || null,
          settlement_state: (settlement || null) as "pending" | "settled" | null,
          // VOIDED rows come too, for their own tab; «همه» leaves them out (listedUnder).
          include_voided: true,
        })
        // An empty result needs one unfiltered look to tell "no orders at
        // all" (empty state) from "nothing matches" (filtered-empty).
        const storeHasOrders = rows.length > 0 || (await listOrders()).length > 0
        if (!cancelled) setLoad({ status: "ready", rows, storeHasOrders })
      } catch (error) {
        if (!cancelled) setLoad({ status: "error", code: errorCode(error) })
      } finally {
        if (!cancelled) setLoadedKey(fetchKey)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [fetchKey])

  const rows = React.useMemo(() => (load.status === "ready" ? load.rows : []), [load])
  const counts = React.useMemo(() => {
    const c: Record<string, number> = { "": rows.filter((r) => listedUnder(r.status, "")).length }
    for (const r of rows) c[r.status] = (c[r.status] ?? 0) + 1
    return c
  }, [rows])
  const awaitingCount = rows.filter((r) => r.awaiting_materials === 1).length
  const visible = rows.filter(
    (r) =>
      listedUnder(r.status, filters.status) &&
      (!filters.awaiting || r.awaiting_materials === 1) &&
      matchesSearch(r, filters.q, toLatinDigits)
  )
  const pageCount = pageCountFor(visible.length, filters.size)
  const page = Math.min(filters.page, pageCount)

  const month = wholeMonthLabel(filters.range)
  const subtitle =
    load.status === "ready" && !load.storeHasOrders
      ? L.emptySubtitle
      : load.status === "ready"
        ? month
          ? L.subtitleMonth(counts[""], month)
          : L.subtitleRange(counts[""])
        : null

  const storeEmpty = load.status === "ready" && !load.storeHasOrders
  const retry = () => setAttempt((a) => a + 1)

  // Bulk «پرداخت‌شده» → «تکمیل‌شده». The ticked ids keep across pages and are dropped when a filter, the tab,
  // the search or the loaded rows change (the key), so a tick never refers to a row that is no longer listed.
  const selectionKey = `${filters.status}|${filters.awaiting}|${filters.q}|${fetchKey}`
  const [selection, setSelection] = React.useState<{ key: string; ids: Selection }>({ key: "", ids: NO_SELECTION })
  const selected = selection.key === selectionKey ? selection.ids : NO_SELECTION
  const plan = React.useMemo(() => planBulk(rows, selected), [rows, selected])
  const [confirmOpen, setConfirmOpen] = React.useState(false)
  const [bulkBusy, setBulkBusy] = React.useState(false)
  const [bulkError, setBulkError] = React.useState<string | null>(null)
  const [bulkNotice, setBulkNotice] = React.useState<string | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])
  const onToggle = (id: number) => setSelection({ key: selectionKey, ids: toggleId(selected, id) })
  const onTogglePage = (ids: number[], on: boolean) => setSelection({ key: selectionKey, ids: setIds(selected, ids, on) })
  const clearSelection = () => setSelection({ key: selectionKey, ids: NO_SELECTION })

  const runBulk = async () => {
    if (!plan.canRun || bulkBusy) return
    setBulkBusy(true)
    setBulkError(null)
    try {
      const result = await bulkUpdateOrderStatus(bulkBody(plan.chosen))
      setConfirmOpen(false)
      setBulkNotice(null)
      setToast(L.bulkDone(result.count))
      retry() // new rows, new key: the selection is dropped with them
    } catch (error) {
      const stale = error instanceof ApiError ? ineligibleCount(error) : null
      if (stale != null) {
        // Some order stopped being PAID meanwhile; the server changed nothing. Read the list again.
        setConfirmOpen(false)
        setBulkNotice(L.bulkStale(stale))
        retry()
      } else {
        setBulkError(L.bulkFailed)
      }
    } finally {
      setBulkBusy(false)
    }
  }
  const bulkBar =
    selected.size > 0 ? (
      <BulkBar count={selected.size} plan={plan} onRun={() => { setBulkError(null); setConfirmOpen(true) }} onClear={clearSelection} mobile={mobile} />
    ) : null
  // Mobile: the bar at the bottom (bulk or new sale) is one fixed box; the list's bottom padding follows its height.
  const [barHeight, setBarHeight] = React.useState(0)
  const barObserver = React.useRef<ResizeObserver | null>(null)
  const barRef = React.useCallback((el: HTMLDivElement | null) => {
    barObserver.current?.disconnect()
    barObserver.current = null
    if (!el) {
      setBarHeight(0)
      return
    }
    const observer = new ResizeObserver(() => setBarHeight(el.offsetHeight))
    observer.observe(el)
    barObserver.current = observer
  }, [])
  const bulkDialogs = (
    <>
      <BulkConfirm open={confirmOpen && plan.canRun} onOpenChange={setConfirmOpen} plan={plan} busy={bulkBusy} error={bulkError} onConfirm={runBulk} mobile={mobile} />
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={L.close} />}
    </>
  )
  const notice = bulkNotice ? (
    <Alert tone="warn" title={L.bulkStaleTitle}>
      {bulkNotice}
    </Alert>
  ) : null

  if (mobile) {
    return (
      <div className="flex flex-col gap-3" style={{ paddingBottom: barHeight + 16 }}>
        {!storeEmpty && (
          <>
            <SearchBox value={search} onChange={setSearch} mobile />
            <MobileFilterChips filters={filters} methods={methods} defaultRange={defaultRange} onOpen={() => setSheetOpen(true)} />
          </>
        )}
        {notice}
        {load.status === "loading" && <LoadingState mobile />}
        {load.status === "error" && <ErrorState code={load.code} onRetry={retry} mobile />}
        {storeEmpty && <EmptyState mobile />}
        {load.status === "ready" && !storeEmpty && (
          <OrderCards
            rows={visible}
            timeZone={timeZone}
            resetKey={`${filters.status}|${filters.awaiting}|${filters.q}|${filters.size}|${fetchKey}`}
            pageSize={filters.size}
            onPageSize={(size) => setFilters({ size })}
            onClearFilters={clearFilters}
            selected={selected}
            onToggle={onToggle}
            onTogglePage={onTogglePage}
          />
        )}
        <MobileFilterSheet
          open={sheetOpen}
          onOpenChange={setSheetOpen}
          filters={filters}
          methods={methods}
          defaultRange={defaultRange}
          today={today}
          onApply={(patch) => setFilters(patch)}
          onClear={clearFilters}
        />
        {!storeEmpty && (
          <div ref={barRef} className="fixed inset-x-0 bottom-0 z-30">
            {bulkBar ?? (
              <WriteOnly>
                <div className="border-t border-border bg-card px-4 pt-3 pb-5">
                  <Link href="/sales/new" className={btnClass("primary", "lg", "w-full")}>
                    <Plus className="size-[18px]" />
                    {L.newSale}
                  </Link>
                </div>
              </WriteOnly>
            )}
          </div>
        )}
        {bulkDialogs}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] text-text-3">{subtitle}</span>
        {!storeEmpty && (
          <WriteOnly>
            <Link href="/sales/new" className={btnClass("primary")}>
              <Plus className="size-4" />
              {L.newSale}
            </Link>
          </WriteOnly>
        )}
      </div>

      {!storeEmpty && (
        <div role="search" aria-label={L.filterAria} className="flex flex-wrap items-center gap-2.5">
          <SearchBox value={search} onChange={setSearch} />
          <ChannelFilter value={filters.channel} onChange={(channel) => setFilters({ channel })} />
          <MethodFilter value={filters.method} methods={methods} onChange={(method) => setFilters({ method })} />
          <Segment
            value={filters.settlement}
            options={SETTLEMENT_OPTIONS}
            onChange={(settlement) => setFilters({ settlement })}
            label={L.settlementAria}
            className="h-10"
          />
          <button
            type="button"
            aria-pressed={filters.awaiting}
            onClick={() => setFilters({ awaiting: !filters.awaiting })}
            className={cn(
              "flex h-10 cursor-pointer items-center gap-2 rounded-lg border bg-card px-3 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/30",
              filters.awaiting ? "border-heading ring-2 ring-heading/40" : "border-border-strong"
            )}
          >
            {awaitingCount > 0 ? L.awaitingFilterCount(awaitingCount) : L.awaitingFilter}
          </button>
          <DateRangePopover value={filters.range} onApply={(range) => setFilters({ range })} />
          <Btn variant="ghost" size="sm" onClick={clearFilters}>
            <X className="size-3.5" />
            {L.clearFilters}
          </Btn>
        </div>
      )}

      {notice}
      {bulkBar}
      {load.status === "loading" && <LoadingState mobile={false} />}
      {load.status === "error" && <ErrorState code={load.code} onRetry={retry} mobile={false} />}
      {storeEmpty && <EmptyState mobile={false} />}
      {load.status === "ready" && !storeEmpty && (
        <OrdersTable
          rows={visible}
          counts={counts}
          status={filters.status}
          page={page}
          pageCount={pageCount}
          timeZone={timeZone}
          onStatus={(status) => setFilters({ status })}
          onPage={(p) => setFilters({ page: p })}
          pageSize={filters.size}
          onPageSize={(size) => setFilters({ size })}
          onClearFilters={clearFilters}
          selected={selected}
          onToggle={onToggle}
          onTogglePage={onTogglePage}
        />
      )}
      {bulkDialogs}
    </div>
  )
}

function SearchBox({
  value,
  onChange,
  mobile,
}: {
  value: string
  onChange: (v: string) => void
  mobile?: boolean
}) {
  return (
    <div className={cn("relative flex items-center", mobile ? "w-full" : "w-[300px]")}>
      <Search className="pointer-events-none absolute start-3 size-4 text-text-3" aria-hidden />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={L.searchPlaceholder}
        aria-label={mobile ? L.searchAriaMobile : L.searchAria}
        className={cn(
          "w-full rounded-lg border border-border-strong bg-card ps-[38px] pe-3 text-sm outline-none placeholder:text-text-3 focus:border-heading focus:ring-3 focus:ring-ring/30",
          mobile ? "h-11" : "h-10"
        )}
      />
    </div>
  )
}

function ChannelFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const label = value ? channelName(value) : L.allChannels
  return (
    <DropdownMenu dir="rtl">
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex h-10 cursor-pointer items-center gap-2.5 rounded-lg border border-border-strong bg-card px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/30"
        >
          <span className="text-text-3">{L.channelLabel}</span>
          <span className="font-bold">{label}</span>
          <ChevronDown className="size-3.5 text-text-3" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-48">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          <DropdownMenuRadioItem value="">{L.allChannels}</DropdownMenuRadioItem>
          {ORDER_CHANNEL_IDS.map((id) => (
            <DropdownMenuRadioItem key={id} value={id}>
              {channelName(id)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}


export const SETTLEMENT_OPTIONS = [
  ["", L.settleAll],
  ["pending", L.settlePending],
  ["settled", L.settleSettled],
] as const satisfies readonly (readonly [SettlementFilter, string])[]

/** The filter's label for a method id (an id the list doesn't know yet reads «روش N»). */
export function methodName(id: string, methods: PaymentMethod[]): string {
  return methods.find((m) => String(m.id) === id)?.name ?? L.unknownMethod(id)
}

function MethodFilter({
  value,
  methods,
  onChange,
}: {
  value: string
  methods: PaymentMethod[]
  onChange: (v: string) => void
}) {
  const label = value ? methodName(value, methods) : L.allMethods
  return (
    <DropdownMenu dir="rtl">
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex h-10 max-w-[260px] cursor-pointer items-center gap-2.5 rounded-lg border border-border-strong bg-card px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/30"
        >
          <span className="shrink-0 text-text-3">{L.methodLabel}</span>
          <ItemName truncate className="font-bold">{label}</ItemName>
          <ChevronDown className="size-3.5 shrink-0 text-text-3" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-56">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange}>
          <DropdownMenuRadioItem value="">{L.allMethods}</DropdownMenuRadioItem>
          {methods.map((m) => (
            <DropdownMenuRadioItem key={m.id} value={String(m.id)}>
              <ItemName>{m.is_active ? m.name : `${m.name} (${L.inactiveTag})`}</ItemName>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
