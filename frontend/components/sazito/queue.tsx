"use client"

import * as React from "react"
import Link from "next/link"
import { Inbox } from "lucide-react"
import { useStoreTimeZone } from "@/components/dashboard/use-dashboard-data"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Segment } from "@/components/common/segment"
import { Toast } from "@/components/common/toast"
import { WriteOnly } from "@/components/common/write-only"
import { LIST_QUERY_KEY } from "@/components/orders/order-figures"
import { Alert, Btn, cardClass } from "@/components/record-sale/primitives"
import { Skeleton } from "@/components/ui/skeleton"
import { useIsMobile } from "@/hooks/use-mobile"
import { getAwaiting, getSazitoOrder, listDiscountReasons, listKits, listPaymentMethods, listSazitoOrders, type SazitoOrder, type SazitoRow } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { ChangedCard } from "./changed-card"
import { C, Q } from "./copy"
import { DecidedList } from "./decided-list"
import { NewCard, type Lists } from "./new-card"
import { PullButton } from "./pull-button"
import { useSazitoStatus } from "./use-sazito-status"

const DEFAULT_TZ = "Asia/Tehran"
/** Every card reads its own order, so only so many are open at once. */
const PAGE = 10

type View = "waiting" | "confirmed" | "ignored"
type Load = { status: "loading" } | { status: "error" } | { status: "ready"; changed: SazitoRow[]; fresh: SazitoRow[]; lists: Lists }

/**
 * «از سازیتو», the second tab of the orders page (accounting-rules section 29): the orders of the web shop that wait. Nothing
 * here is a sale until «تأیید و ثبت», and nothing of it is in the orders list, its filters or its totals.
 */
export function SazitoQueue() {
  useCurrency()
  const mobile = useIsMobile()
  const timeZone = useStoreTimeZone() ?? DEFAULT_TZ
  const [view, setView] = React.useState<View>("waiting")
  const [attempt, setAttempt] = React.useState(0)
  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [shown, setShown] = React.useState(PAGE)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])
  const [pullProblem, setPullProblem] = React.useState<string | null>(null)
  const reload = React.useCallback(() => setAttempt((a) => a + 1), [])
  const { status, running, refresh, pull } = useSazitoStatus(reload)

  // «بازگشت» of an order opened from here comes back to this tab.
  React.useEffect(() => {
    try {
      window.sessionStorage.setItem(LIST_QUERY_KEY, "tab=sazito")
    } catch {
      // Storage unavailable (private mode): it opens the plain list.
    }
  }, [])

  React.useEffect(() => {
    let cancelled = false
    Promise.all([listSazitoOrders("attention"), listSazitoOrders("new"), listKits(true), listPaymentMethods(), listDiscountReasons()]).then(
      ([changed, fresh, kits, methods, reasons]) =>
        !cancelled && setLoad({ status: "ready", changed, fresh, lists: { kits, methods, reasons } }),
      () => !cancelled && setLoad({ status: "error" })
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  const done = (message: string) => {
    setToast(message)
    reload()
    refresh()
    // It may have been recorded as waiting for materials: the menu's other number.
    getAwaiting().catch(() => undefined)
  }
  const retry = () => {
    setLoad({ status: "loading" })
    reload()
  }

  const waiting = load.status === "ready" ? load.changed.length + load.fresh.length : 0
  const views = [
    ["waiting", Q.viewWaiting(waiting)],
    ["confirmed", Q.viewConfirmed],
    ["ignored", Q.viewIgnored],
  ] as const

  // The changed ones first: they concern a sale that is already in the books.
  const rows = load.status === "ready" ? [...load.changed, ...load.fresh] : []
  const notice = !status
    ? null
    : status.is_set_up !== 1
      ? Q.notSetUp
      : status.import_from == null
        ? Q.noStart
        : status.last_error
          ? (C.errors[status.last_error] ?? C.errorOther)
          : null

  return (
    <div className="flex flex-col gap-4 pb-6">
      <p className="text-[13px] text-text-3">{Q.subtitle}</p>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segment value={view} options={views} onChange={setView} label={Q.viewsAria} mobile={mobile} className="w-full sm:w-fit" />
        <div className="flex flex-wrap items-center gap-3">
          {status && (
            <span className="text-xs text-text-3">
              {status.last_read_at ? Q.lastRead(formatJalaliDateTime(status.last_read_at, timeZone)) : Q.neverRead}
            </span>
          )}
          {status?.is_set_up === 1 && status.import_from != null && (
            <PullButton running={running} pull={pull} onProblem={setPullProblem} className={mobile ? "h-11" : undefined} />
          )}
        </div>
      </div>
      {pullProblem && <Alert tone="warn">{pullProblem}</Alert>}
      {notice && (
        <Alert tone="warn" icon="triangle">
          {notice}{" "}
          <WriteOnly>
            <Link href="/settings/#sazito" className="font-bold whitespace-nowrap text-heading underline underline-offset-4">
              {Q.toConnection}
            </Link>
          </WriteOnly>
        </Alert>
      )}

      {view !== "waiting" ? (
        <DecidedList key={view} view={view} attempt={attempt} timeZone={timeZone} mobile={mobile} onDone={done} onRetry={reload} />
      ) : load.status === "loading" ? (
        <LoadingBlock mobile={mobile} label={Q.loading} />
      ) : load.status === "error" ? (
        <ErrorBlock title={Q.errorTitle} body={Q.errorBody} retry={Q.retry} onRetry={retry} mobile={mobile} />
      ) : rows.length === 0 ? (
        <StateShell icon={Inbox} title={Q.emptyWaiting} body={Q.emptyWaitingBody} mobile={mobile} />
      ) : (
        <div className="flex max-w-[820px] flex-col gap-3">
          {rows.slice(0, shown).map((row) => (
            // A new version of an order is a new card: nothing chosen on the old one is carried over.
            <OrderCard
              key={`${row.sazito_id}:${row.state}:${row.fingerprint}`}
              row={row}
              lists={load.lists}
              timeZone={timeZone}
              mobile={mobile}
              onDone={done}
              onChanged={reload}
            />
          ))}
          {rows.length > shown && (
            <Btn className="self-center" onClick={() => setShown((n) => n + PAGE)}>
              {Q.more(Math.min(PAGE, rows.length - shown))}
            </Btn>
          )}
        </div>
      )}
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={Q.close} />}
    </div>
  )
}

function OrderCard({
  row,
  onChanged,
  ...rest
}: {
  row: SazitoRow
  lists: Lists
  timeZone: string
  mobile: boolean
  onDone: (message: string) => void
  onChanged: () => void
}) {
  const [load, setLoad] = React.useState<SazitoOrder | "loading" | "error">("loading")
  const [attempt, setAttempt] = React.useState(0)
  const again = () => setAttempt((a) => a + 1)

  React.useEffect(() => {
    let cancelled = false
    getSazitoOrder(row.sazito_id).then(
      (order) => !cancelled && setLoad(order),
      () => !cancelled && setLoad("error")
    )
    return () => {
      cancelled = true
    }
  }, [row.sazito_id, attempt])

  if (load === "loading") return <Skeleton className="h-64 rounded-xl bg-surface-2" />
  if (load === "error")
    return (
      <div className={cn(cardClass, "flex flex-wrap items-center justify-between gap-3 p-4 text-[13px]")}>
        <span>
          <bdi dir="ltr">{row.order_number}</bdi> · {Q.errorTitle}
        </span>
        <Btn size="sm" onClick={again}>
          {Q.retry}
        </Btn>
      </div>
    )
  if (load.state !== "NEW" || !load.draft) return <ChangedCard order={load} {...rest} />
  return (
    <NewCard
      order={load}
      draft={load.draft}
      {...rest}
      onChanged={() => {
        again()
        onChanged()
      }}
    />
  )
}
