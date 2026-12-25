"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { Loader2, Lock, LockOpen } from "lucide-react"
import { DateField } from "@/components/common/date-field"
import { Money } from "@/components/common/money"
import { StateShell } from "@/components/common/screen-states"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Alert, Btn, Help, Label, cardClass } from "@/components/record-sale/primitives"
import { Skeleton } from "@/components/ui/skeleton"
import {
  ApiError,
  closePeriod,
  previewClosing,
  reopenClosing,
  type Closing,
  type ClosingPreview,
} from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { lastEndedMonthEnd } from "@/lib/partners"
import { cn } from "@/lib/utils"
import { S } from "./copy"
import { ConfirmDialog, errorText } from "./shared"
import { WriteBtn } from "@/components/common/write-only"

type Preview = { key: string; status: "ready"; data: ClosingPreview } | { key: string; status: "error"; text: string }

/** A signed profit figure: the sign is the real one, a drop is red. */
function Signed({ value }: { value: number }) {
  return <Money value={value} className={cn("font-semibold", value < 0 && "text-loss")} />
}

/** «بستن دوره»: the preview of both profit figures, then the closing itself. */
function CloseDialog({
  open,
  today,
  mobile,
  onClose,
  onSaved,
}: {
  open: boolean
  today: string
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [end, setEnd] = React.useState(() => lastEndedMonthEnd(today))
  const [note, setNote] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  const [preview, setPreview] = React.useState<Preview | null>(null)

  const [wasOpen, setWasOpen] = React.useState(false)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setEnd(lastEndedMonthEnd(today))
      setNote("")
      setSaveError(null)
      setPreview(null)
    }
  }

  React.useEffect(() => {
    if (!open) return
    let cancelled = false
    previewClosing(end).then(
      (data) => !cancelled && setPreview({ key: end, status: "ready", data }),
      (e: unknown) => !cancelled && setPreview({ key: end, status: "error", text: errorText(e) })
    )
    return () => {
      cancelled = true
    }
  }, [open, end])

  const current = preview && preview.key === end ? preview : null
  const ready = current?.status === "ready" ? current.data : null

  const save = async () => {
    if (busy || !ready) return
    setBusy(true)
    setSaveError(null)
    try {
      await closePeriod(end, note.trim() || null)
      onSaved()
    } catch (e) {
      setSaveError({ message: errorText(e), code: (e instanceof ApiError && e.code) || "UNKNOWN" })
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && !busy && onClose()}
      mobile={mobile}
      title={S.closeTitle}
      busy={busy}
      footer={
        <>
          <Btn
            variant="primary"
            size={mobile ? "lg" : "md"}
            className={mobile ? "grow" : undefined}
            disabled={busy || !ready}
            aria-busy={busy || undefined}
            onClick={() => void save()}
          >
            {busy && <Loader2 className="size-4 animate-spin" />}
            {S.confirmClose}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={onClose}>
            {S.cancel}
          </Btn>
        </>
      }
    >
      {saveError && <SaveError {...saveError} />}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="cl-end">{S.periodEnd}</Label>
        <DateField id="cl-end" value={end} today={today} onChange={setEnd} todayLabel={S.today} mobile={mobile} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="cl-note" optional>
          {S.note}
        </Label>
        <input id="cl-note" dir="auto" value={note} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
      {!current ? (
        <Skeleton className="h-24 rounded-[10px] bg-surface-2" />
      ) : current.status === "error" ? (
        <Alert tone="err">{current.text}</Alert>
      ) : (
        <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-2 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
          <dt className="text-text-3">{S.previewRange}</dt>
          <dd className="tabular-nums">{S.period(current.data.period_start, current.data.period_end)}</dd>
          <dt className="text-text-3">{S.previewProfit}</dt>
          <dd className="text-end">
            <Signed value={current.data.net_profit} />
          </dd>
          <dt className="text-text-3">{S.previewDistributable}</dt>
          <dd className="text-end">
            <Signed value={current.data.distributable_profit} />
          </dd>
        </dl>
      )}
      <Help>{S.closeHelp}</Help>
    </DrawerShell>
  )
}

/** The closings, newest first; only the latest active one can be reopened. */
export function ClosingsTab({
  rows,
  today,
  mobile,
  onClosed,
  onReopened,
}: {
  rows: Closing[]
  today: string
  mobile: boolean
  onClosed: () => void
  onReopened: () => void
}) {
  const [closing, setClosing] = React.useState(false)
  const [reopening, setReopening] = React.useState<Closing | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  const reopen = async () => {
    if (!reopening) return
    setBusy(true)
    setError(null)
    try {
      await reopenClosing(reopening.id, null)
      setReopening(null)
      onReopened()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const line = (label: string, value: React.ReactNode) => (
    <>
      <dt className="text-text-3">{label}</dt>
      <dd className="text-end">{value}</dd>
    </>
  )

  return (
    <div className="flex flex-col gap-3">
      <p className="text-[13px] text-text-3">{S.closingsIntro}</p>
      <WriteBtn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? undefined : "self-start"} onClick={() => setClosing(true)}>
        <Lock className="size-4" aria-hidden />
        {S.closePeriod}
      </WriteBtn>
      {rows.length === 0 ? (
        <StateShell icon={Lock} mobile={mobile} title={S.closingsEmptyTitle} body={S.closingsEmptyBody} />
      ) : (
        <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {rows.map((c) => (
            <li key={c.id} className={cn(cardClass, "flex flex-col gap-3 px-4 py-3.5 text-[13px]", c.reopened_at && "opacity-70")}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <b className="text-[14px] tabular-nums text-heading">{S.period(c.period_start, c.period_end)}</b>
                {c.reopened_at && (
                  <span className="rounded-md bg-surface-2 px-1.5 py-0.5 text-[11px] text-text-3">
                    {S.reopened} · {formatJalali(c.reopened_at.slice(0, 10), "yyyy/MM/dd")}
                  </span>
                )}
              </div>
              {c.paid_amount !== null && <span className="text-xs text-text-3">{S.fromPayoutClosing(c.paid_amount)}</span>}
              <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5">
                {line(S.atClosing, <Signed value={c.net_profit_at_closing} />)}
                {line(S.now, <Signed value={c.net_profit_now} />)}
                {line(S.change, <Signed value={c.change_since_closing} />)}
                {c.distributable_at_closing !== null &&
                  line(S.distributableAtClosing, <Signed value={c.distributable_at_closing} />)}
                {line(S.distributableNow, <Signed value={c.distributable_now} />)}
              </dl>
              {c.note && (
                <p dir="auto" className="text-xs text-text-2">
                  <ItemName>{c.note}</ItemName>
                </p>
              )}
              {c.can_reopen === 1 && (
                <WriteBtn
                  size={mobile ? "lg" : "sm"}
                  className="self-start"
                  onClick={() => {
                    setError(null)
                    setReopening(c)
                  }}
                >
                  <LockOpen className="size-3.5" aria-hidden />
                  {S.reopen}
                </WriteBtn>
              )}
            </li>
          ))}
        </ul>
      )}
      <CloseDialog
        open={closing}
        today={today}
        mobile={mobile}
        onClose={() => setClosing(false)}
        onSaved={() => {
          setClosing(false)
          onClosed()
        }}
      />
      <ConfirmDialog
        open={reopening != null}
        title={S.reopenTitle}
        confirmLabel={S.confirmReopen}
        busy={busy}
        error={error}
        onConfirm={() => void reopen()}
        onClose={() => setReopening(null)}
      >
        {reopening && <b className="tabular-nums">{S.period(reopening.period_start, reopening.period_end)}</b>}
        <p>{S.reopenBody}</p>
      </ConfirmDialog>
    </div>
  )
}
