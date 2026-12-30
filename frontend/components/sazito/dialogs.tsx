"use client"

// writes: opened only from components/sazito/new-card.tsx
import * as React from "react"
import { EyeOff, Link2 } from "lucide-react"
import { ErrorCodeLine } from "@/components/common/error-code-line"
import { ItemPicker } from "@/components/common/item-picker"
import { ConfirmShell } from "@/components/orders/detail/confirm-shell"
import { Alert, Btn, Label, inputClass } from "@/components/record-sale/primitives"
import { ignoreSazitoOrder, linkSazitoOrder, listOrders, type OrderListItem, type SazitoOrder } from "@/lib/api"
import { formatJalali, shiftDays, utcToLocal } from "@/lib/jalali"
import { formatMoney } from "@/lib/money"
import { problemOf, staleCode, type Problem } from "./bits"
import { Q } from "./copy"

type Props = { order: SazitoOrder; mobile: boolean; onClose: () => void; onDone: (message: string) => void; onStale: (why: string) => void }

/** How far around the order's own day an order typed by hand is looked for. */
const LINK_DAYS = 30

/** «قبلاً دستی ثبت شده»: the order in the app that this one is. */
export function LinkDialog({ order, first, timeZone, mobile, onClose, onDone, onStale }: Props & { first: number | null; timeZone: string }) {
  const [rows, setRows] = React.useState<OrderListItem[] | "loading" | "error">("loading")
  const [picked, setPicked] = React.useState<number | null>(first)
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<Problem | null>(null)
  const day = utcToLocal(order.placed_at, timeZone)?.iso ?? order.placed_at.slice(0, 10)

  React.useEffect(() => {
    let cancelled = false
    listOrders({ channel: "WEBSITE", start_date: shiftDays(day, -LINK_DAYS), end_date: shiftDays(day, LINK_DAYS) }).then(
      (found) => !cancelled && setRows(found.filter((o) => o.sazito_order_number == null && o.status !== "DRAFT")),
      () => !cancelled && setRows("error")
    )
    return () => {
      cancelled = true
    }
  }, [day])

  const list = Array.isArray(rows) ? rows : []
  const chosen = list.find((o) => o.id === picked)
  const total = order.snapshot.total

  const run = async () => {
    if (picked == null) return
    setBusy(true)
    setProblem(null)
    try {
      await linkSazitoOrder(order.sazito_id, order.fingerprint, picked)
      onDone(Q.linked(order.order_number))
    } catch (e) {
      const code = staleCode(e)
      if (code) {
        onClose()
        return onStale(Q.stale[code](order.order_number))
      }
      setProblem(problemOf(e, Q.errorBody))
      setBusy(false)
    }
  }

  return (
    <ConfirmShell
      open
      onOpenChange={(open) => !open && onClose()}
      mobile={mobile}
      busy={busy}
      danger={false}
      icon={Link2}
      title={Q.linkTitle}
      subtitle={Q.orderNumber(order.order_number)}
      confirmLabel={Q.linkGo}
      confirmDisabled={!chosen}
      onConfirm={() => void run()}
    >
      <p className="text-[13px] leading-[21px] text-text-2">{Q.linkBody}</p>
      {rows === "error" && <Alert tone="err">{Q.linkLoadError}</Alert>}
      <ItemPicker
        items={list.map((o) => ({
          id: o.id,
          name: `${o.invoice_number ?? o.id} · ${o.customer_name ?? Q.noName}`,
          sub: `${formatJalali(utcToLocal(o.sale_moment, timeZone)?.iso ?? o.sale_moment.slice(0, 10), "yyyy/MM/dd")} · ${formatMoney(o.customer_total)}`,
        }))}
        value={picked}
        onPick={(id) => {
          setPicked(id)
          setProblem(null)
        }}
        placeholder={rows === "loading" ? Q.loading : Q.linkPick}
        searchLabel={Q.linkSearch}
        emptyText={rows === "loading" ? Q.loading : Q.linkEmpty}
        noMatchText={Q.linkNoMatch}
        mobile={mobile}
        disabled={busy || !Array.isArray(rows)}
      />
      {chosen && chosen.customer_total !== total && (
        <Alert tone="warn" icon="triangle">
          {Q.linkDiffers(formatMoney(total), formatMoney(chosen.customer_total))}
        </Alert>
      )}
      <ProblemAlert problem={problem} />
    </ConfirmShell>
  )
}

/** «کنار گذاشتن», with its reason. */
export function IgnoreDialog({ order, mobile, onClose, onDone, onStale }: Props) {
  const id = React.useId()
  const [reason, setReason] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<Problem | null>(null)

  const run = async () => {
    setBusy(true)
    setProblem(null)
    try {
      await ignoreSazitoOrder(order.sazito_id, order.fingerprint, reason.trim())
      onDone(Q.ignored(order.order_number))
    } catch (e) {
      const code = staleCode(e)
      if (code) {
        onClose()
        return onStale(Q.stale[code](order.order_number))
      }
      setProblem(problemOf(e, Q.errorBody))
      setBusy(false)
    }
  }

  return (
    <ConfirmShell
      open
      onOpenChange={(open) => !open && onClose()}
      mobile={mobile}
      busy={busy}
      danger={false}
      icon={EyeOff}
      title={Q.ignoreTitle}
      subtitle={Q.orderNumber(order.order_number)}
      confirmLabel={Q.ignore}
      confirmDisabled={reason.trim() === ""}
      onConfirm={() => void run()}
    >
      <p className="text-[13px] leading-[21px] text-text-2">{Q.ignoreBody}</p>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={id}>{Q.ignoreReason}</Label>
        <input id={id} value={reason} maxLength={500} disabled={busy} onChange={(e) => setReason(e.target.value)} className={inputClass()} />
        <div className="flex flex-wrap gap-2 pt-1">
          {Q.ignoreReasons.map((text) => (
            <Btn key={text} size="sm" disabled={busy} onClick={() => setReason(text)}>
              {text}
            </Btn>
          ))}
        </div>
      </div>
      <ProblemAlert problem={problem} />
    </ConfirmShell>
  )
}

function ProblemAlert({ problem }: { problem: Problem | null }) {
  if (!problem) return null
  return (
    <Alert tone="err">
      {problem.message}
      <ErrorCodeLine code={problem.code} />
    </Alert>
  )
}
