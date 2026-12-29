"use client"

import * as React from "react"
import { Loader2 } from "lucide-react"
import { JalaliDatePicker } from "@/components/jalali-date-picker"
import { WriteBtn, WriteOnly } from "@/components/common/write-only"
import { Alert, Help, InlineMessage, Label, inputClass } from "@/components/record-sale/primitives"
import { updateSazitoSettings, type SazitoStatus } from "@/lib/api"
import { formatJalaliDateTime, utcToLocal } from "@/lib/jalali"
import { toPersianDigits } from "@/lib/persian-numbers"
import { readTime } from "@/lib/sazito"
import { cn } from "@/lib/utils"
import { problemOf } from "./bits"
import { C, Q } from "./copy"
import { PullButton } from "./pull-button"
import { useSazitoStatus } from "./use-sazito-status"

type Sazito = ReturnType<typeof useSazitoStatus>

/** Is it connected, when did it last read, and from which moment on. The key itself is entered on the server only. */
export function Connection({
  sazito,
  timeZone,
  mobile,
  onToast,
}: {
  sazito: Sazito & { status: SazitoStatus }
  timeZone: string
  mobile: boolean
  onToast: (message: string) => void
}) {
  const { status, running, pull, setStatus } = sazito
  const [problem, setProblem] = React.useState<string | null>(null)
  const when = (utc: string | null) => (utc ? formatJalaliDateTime(utc, timeZone) : C.never)
  return (
    <div className="flex flex-col gap-3">
      <dl className={cn("m-0 grid gap-x-6 gap-y-2 text-[13px]", !mobile && "grid-cols-2")}>
        <Fact name={C.setUp} value={<Ready on={status.is_set_up === 1} />} />
        <Fact name={C.webhook} value={<Ready on={status.webhook_ready === 1} />} />
        <Fact name={C.lastRead} value={when(status.last_read_at)} />
        <Fact name={C.lastWebhook} value={when(status.last_webhook_at)} />
        {status.next_read_in_seconds != null && <Fact name={C.nextRead} value={C.nextIn(status.next_read_in_seconds)} />}
      </dl>
      <Help>{C.serverOnly}</Help>
      {status.last_error && (
        <Alert tone="err" title={status.last_error_at ? C.errorAt(when(status.last_error_at)) : undefined}>
          {C.errors[status.last_error] ?? (
            <>
              {C.errorOther} <bdi dir="ltr">({status.last_error})</bdi>
            </>
          )}
        </Alert>
      )}
      {status.unreadable_orders.length > 0 && (
        <Alert tone="warn" icon="triangle">
          {C.unreadable(status.unreadable_orders.map((n) => toPersianDigits(String(n))).join("، "))}
        </Alert>
      )}
      {problem && <Alert tone="warn">{problem}</Alert>}
      {status.is_set_up === 1 && status.import_from != null && (
        <PullButton running={running} pull={pull} onProblem={setProblem} className={mobile ? "h-11 w-full" : "w-fit"} />
      )}
      <Start key={status.import_from ?? "none"} status={status} timeZone={timeZone} mobile={mobile} onSaved={(s) => {
        setStatus(s)
        onToast(C.startSaved)
      }} />
    </div>
  )
}

function Fact({ name, value }: { name: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-text-2">{name}</dt>
      <dd className="m-0 text-end font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

const Ready = ({ on }: { on: boolean }) => (
  <span className={cn("inline-flex h-6 items-center rounded-md px-2 text-xs", on ? "bg-profit-soft text-profit" : "bg-warn-soft text-warn")}>
    {on ? C.ready : C.notReady}
  </span>
)

/** Nothing placed before this moment is ever taken in, and nothing at all is read while it is not set. */
function Start({ status, timeZone, mobile, onSaved }: { status: SazitoStatus; timeZone: string; mobile: boolean; onSaved: (s: SazitoStatus) => void }) {
  const id = React.useId()
  const saved = status.import_from ? utcToLocal(status.import_from, timeZone) : null
  const [day, setDay] = React.useState<string | null>(saved?.iso ?? null)
  const [typed, setTyped] = React.useState(toPersianDigits(saved?.time ?? "00:00"))
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<string | null>(null)
  const time = readTime(typed)
  const same = day === (saved?.iso ?? null) && time === saved?.time

  const save = async () => {
    if (!day || !time) return
    setBusy(true)
    setProblem(null)
    try {
      onSaved(await updateSazitoSettings({ import_from: `${day} ${time}` }))
    } catch (e) {
      setProblem(problemOf(e, Q.errorBody).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-[10px] bg-surface-2 p-3">
      <span className="text-[13px]">
        <b>{C.start}:</b> {status.import_from ? formatJalaliDateTime(status.import_from, timeZone) : C.startNone}
      </span>
      <Help>{C.startHelp}</Help>
      <WriteOnly>
        <div className={cn("flex gap-3", mobile ? "flex-col" : "flex-wrap items-end")}>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-day`}>{C.startDay}</Label>
            <JalaliDatePicker id={`${id}-day`} value={day} onChange={setDay} disabled={busy} className={cn("bg-card", mobile ? "h-12 w-full" : "h-10")} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-time`}>{C.startTime}</Label>
            <input
              id={`${id}-time`}
              dir="ltr"
              inputMode="numeric"
              value={typed}
              placeholder={C.startTimeHint}
              disabled={busy}
              onChange={(e) => setTyped(e.target.value)}
              className={inputClass(time ? null : "error", mobile ? "h-12" : "w-28")}
            />
          </div>
          <WriteBtn className={mobile ? "h-12" : undefined} disabled={busy || same || !day || !time} aria-busy={busy || undefined} onClick={() => void save()}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.startSave}
          </WriteBtn>
        </div>
        {!time && <InlineMessage severity="error">{C.startTimeBad}</InlineMessage>}
        {problem && <Alert tone="err">{problem}</Alert>}
      </WriteOnly>
    </div>
  )
}
