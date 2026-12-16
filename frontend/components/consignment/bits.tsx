"use client"

import * as React from "react"
import { Minus, Plus } from "lucide-react"
import { ItemPicker, type PickerItem } from "@/components/common/item-picker"
import { badgeBase } from "@/components/common/status"
import { METHOD_LABELS, METHOD_ORDER } from "@/components/purchases/copy"
import { cardClass } from "@/components/record-sale/primitives"
import { getSettings, type SupplierPaymentMethod } from "@/lib/api"
import type { PaymentStatus } from "@/lib/consignment"
import { formatJalali } from "@/lib/jalali"
import { formatNumber } from "@/lib/persian-numbers"
import { DEFAULT_TZ, storeToday } from "@/lib/store-day"
import { cn } from "@/lib/utils"
import { C } from "./copy"

/** The store's time zone (from the settings; Asia/Tehran until they load) and a `today()` read at the moment it is needed. */
export function useStoreDay() {
  const [timeZone, setTimeZone] = React.useState(DEFAULT_TZ)
  React.useEffect(() => {
    let cancelled = false
    getSettings().then(
      (s) => !cancelled && setTimeZone(s.timezone || DEFAULT_TZ),
      () => {}
    )
    return () => {
      cancelled = true
    }
  }, [])
  const today = React.useCallback(() => storeToday(new Date(), timeZone), [timeZone])
  return { timeZone, today }
}

/** A store day ("YYYY-MM-DD", as the API gives it) in Jalali digits. */
export const dayText = (iso: string) => formatJalali(iso, "yyyy/MM/dd")

const PAY_TONE: Record<PaymentStatus, string> = {
  UNPAID: "bg-warn-soft text-warn",
  PARTIAL: "bg-info-soft text-info",
  PAID: "bg-profit-soft text-profit",
}

/** «پرداخت‌نشده» / «پرداخت بخشی» / «پرداخت‌شده» of a consignment sale (from the API's `consignment_payment`/`payment_status`). */
export function PaymentBadge({ status, className }: { status: PaymentStatus; className?: string }) {
  return <span className={cn(badgeBase, PAY_TONE[status], className)}>{C.status[status]}</span>
}

/** A labelled figure in the header of the consignee page. */
export function StatTile({ label, children, tone }: { label: string; children: React.ReactNode; tone?: "loss" | null }) {
  return (
    <div className={cn(cardClass, "flex min-w-0 flex-col gap-1 px-4 py-3.5")}>
      <span className="text-xs text-text-3">{label}</span>
      <span className={cn("truncate text-[17px] font-bold", tone === "loss" && "text-loss")}>{children}</span>
    </div>
  )
}

/** A count from 0 to `max`: − and + buttons and a typed number (clamped); a phone-sized target at `mobile`. */
export function QtyStepper({
  count,
  max,
  onValue,
  mobile,
  label,
}: {
  count: number
  max: number
  onValue: (n: number) => void
  mobile?: boolean
  label: string
}) {
  const btn = cn(
    "flex h-full cursor-pointer items-center justify-center bg-surface-2 text-text-2 outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/30 disabled:cursor-not-allowed disabled:opacity-45",
    mobile ? "w-11" : "w-9"
  )
  return (
    <div className={cn("flex w-[132px] shrink-0 items-center overflow-hidden rounded-lg border border-border-strong bg-card", mobile ? "h-11" : "h-10")}>
      <button type="button" className={btn} aria-label={C.qty} disabled={count >= max} onClick={() => onValue(Math.min(max, count + 1))}>
        <Plus className="size-3.5" />
      </button>
      <input
        inputMode="numeric"
        aria-label={label}
        value={formatNumber(count)}
        onChange={(e) => {
          const digits = e.target.value
            .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
            .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660))
            .replace(/\D/g, "")
          onValue(Math.min(max, digits === "" ? 0 : Number(digits)))
        }}
        onFocus={(e) => e.currentTarget.select()}
        className="h-full w-full min-w-0 bg-transparent text-center tabular-nums outline-none"
      />
      <button type="button" className={btn} aria-label={C.qty} disabled={count <= 0} onClick={() => onValue(Math.max(0, count - 1))}>
        <Minus className="size-3.5" />
      </button>
    </div>
  )
}

/** The Persian message of a failed save (the API's message and a code), shown when it is not a known refusal. */
export function codeOf(e: { status: number; code?: string | null }, prefix: string): string {
  return e.status === 0 ? "NET_TIMEOUT" : (e.code ?? `${prefix}_${e.status}`)
}

const METHOD_ITEMS: PickerItem[] = METHOD_ORDER.map((m, i) => ({ id: i + 1, name: METHOD_LABELS[m] }))

/** The payment method of a consignee payment: the same fixed list as a supplier payment (cash, card to card, …). */
export function MethodPicker({
  id,
  value,
  onChange,
  mobile,
}: {
  id: string
  value: SupplierPaymentMethod
  onChange: (m: SupplierPaymentMethod) => void
  mobile: boolean
}) {
  return (
    <ItemPicker
      id={id}
      items={METHOD_ITEMS}
      value={METHOD_ORDER.indexOf(value as (typeof METHOD_ORDER)[number]) + 1}
      onPick={(i) => onChange(METHOD_ORDER[i - 1] ?? "OTHER")}
      placeholder={C.payMethod}
      searchLabel={C.payMethod}
      emptyText={C.payMethod}
      noMatchText={() => C.payMethod}
      mobile={mobile}
    />
  )
}
