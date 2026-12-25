"use client"

import * as React from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { Landmark } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { Collapsible } from "@/components/common/collapsible"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Toast } from "@/components/common/toast"
import { Alert, cardClass } from "@/components/record-sale/primitives"
import { getBankBalances, getMoneyPosition, type BankBalances, type BankMonth, type MoneyPosition } from "@/lib/api"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { BankDialog } from "./bank-dialog"
import { C, monthTitle } from "./copy"
import { MissingMonthRow, PositionCard } from "./position-card"
import { WriteBtn } from "@/components/common/write-only"
import { useCanWrite } from "@/lib/use-session"

type Data = { status: "loading" } | { status: "error" } | { status: "ready"; banks: BankBalances; position: MoneyPosition }

const monthKey = (m: { jalali_year: number; jalali_month: number }) => `${m.jalali_year}-${m.jalali_month}`

/**
 * نقدینگی: per ended month the owner's bank balance, and from it what the business has, owes and is worth, with the
 * change since the previous saved month explained (accounting-rules §26). Every figure comes from db/. ?enter=1405-08
 * (the reminder's link) opens that month's entry.
 */
export function CashPositionPage() {
  useCurrency()
  const mobile = useIsMobile()
  const canWrite = useCanWrite()
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()

  const [data, setData] = React.useState<Data>({ status: "loading" })
  const [reloadKey, setReloadKey] = React.useState(0)
  const [editing, setEditing] = React.useState<BankMonth | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])
  // The reminder's link (?enter=1405-8): that month's entry opens once, when the data first arrives.
  const enterRef = React.useRef(params.get("enter"))

  React.useEffect(() => {
    let cancelled = false
    Promise.all([getBankBalances(), getMoneyPosition()]).then(
      ([banks, position]) => {
        if (cancelled) return
        setData({ status: "ready", banks, position })
        const enter = enterRef.current
        if (enter) {
          enterRef.current = null
          const month = banks.months.find((m) => monthKey(m) === enter.replace(/^(\d+)-0?(\d+)$/, "$1-$2"))
          if (month && canWrite) setEditing(month)
          router.replace(pathname, { scroll: false })
        }
      },
      () => !cancelled && setData({ status: "error" })
    )
    return () => {
      cancelled = true
    }
  }, [reloadKey, pathname, router, canWrite])
  const reload = () => {
    if (data.status === "error") setData({ status: "loading" })
    setReloadKey((k) => k + 1)
  }

  if (data.status === "loading") return <LoadingBlock mobile={mobile} label={C.loadingAria} />
  if (data.status === "error")
    return <ErrorBlock title={C.errorTitle} body={C.errorBody} retry={C.retry} onRetry={reload} mobile={mobile} />

  const { banks, position } = data
  const rows = new Map(position.rows.map((r) => [monthKey(r), r]))
  const months = [...banks.months].reverse() // newest first
  const missing = banks.missing_month
  const openMissing = () => {
    if (!missing) return
    setEditing(banks.months.find((m) => monthKey(m) === monthKey(missing)) ?? null)
  }

  return (
    <div className={cn("flex flex-col", mobile ? "gap-3 pb-6" : "gap-5")}>
      <p className="text-sm text-text-2">{C.intro}</p>

      {missing && (
        <Alert
          tone="warn"
          icon="triangle"
          action={
            <WriteBtn size="sm" variant="primary" onClick={openMissing}>
              {C.reminderCta}
            </WriteBtn>
          }
        >
          {C.reminder(monthTitle(missing))}
        </Alert>
      )}

      <section className={cn(cardClass, "px-4 py-3")}>
        <Collapsible label={C.stockInfoTitle}>
          <p className="pt-2 text-[13px] leading-7 text-text-2">{C.stockInfo}</p>
        </Collapsible>
      </section>

      {months.length === 0 ? (
        <StateShell icon={Landmark} mobile={mobile} title={C.emptyTitle} body={C.emptyBody} />
      ) : (
        months.map((m) => {
          const row = rows.get(monthKey(m))
          return row && m.entry ? (
            <PositionCard key={monthKey(m)} row={row} onEdit={() => setEditing(m)} mobile={mobile} />
          ) : (
            <MissingMonthRow key={monthKey(m)} month={m} onEnter={() => setEditing(m)} mobile={mobile} />
          )
        })
      )}

      <BankDialog
        month={editing}
        mobile={mobile}
        onClose={() => setEditing(null)}
        onSaved={() => {
          setEditing(null)
          setToast(C.toastSaved)
          reload()
        }}
      />
      {toast && <Toast title={toast} closeLabel={C.close} onClose={closeToast} />}
    </div>
  )
}
