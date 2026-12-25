"use client"

// writes: opened only from components/loans/loan-page.tsx, components/loans/loans-page.tsx
import * as React from "react"
import { PreviewError } from "@/components/common/preview-error"
import { Loader2 } from "lucide-react"
import { Money } from "@/components/common/money"
import { Collapsible } from "@/components/common/collapsible"
import { ClosedDayWarning } from "@/components/common/closed-day-warning"
import { JalaliDatePicker } from "@/components/jalali-date-picker"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Help, InlineMessage, IntInput, Label, MoneyInput } from "@/components/record-sale/primitives"
import {
  createLoan,
  previewLoan,
  updateLoan,
  type Loan,
  type LoanCreateBody,
  type LoanPreview,
  type LoanUpdateBody,
} from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { formatNumber, parseDecimal, toPersianDigits } from "@/lib/persian-numbers"
import { errorLine, todayOf } from "./bits"
import { L } from "./copy"

type Amount = number | null | undefined
const rialOf = (v: Amount) => (typeof v === "number" ? v : 0)
const ratePercent = (bps: number) => toPersianDigits(String(bps / 100)).replace(".", "٫")

/** The typed yearly rate «۲۳٫۵» as basis points; "" = none (undefined = unreadable). */
function rateBps(text: string): number | null | undefined {
  if (text.trim() === "") return null
  const n = parseDecimal(text)
  return n === null || n < 0 || n > 1000 ? undefined : Math.round(n * 100)
}

/**
 * «وام جدید» / «ویرایش وام». The terms show a live preview from the server (received into the bank, the exact total interest,
 * the implied rate, the schedule); the screen computes nothing itself. A loan with payments only changes lender, rate, note.
 */
export function LoanDialog({
  open,
  loan,
  mobile,
  onClose,
  onSaved,
}: {
  open: boolean
  loan: Loan | null
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [lender, setLender] = React.useState("")
  const [received, setReceived] = React.useState<string | null>(null)
  const [principal, setPrincipal] = React.useState<Amount>(undefined)
  const [count, setCount] = React.useState(12)
  const [amount, setAmount] = React.useState<Amount>(undefined)
  const [firstDue, setFirstDue] = React.useState<string | null>(null)
  const [fee, setFee] = React.useState<Amount>(undefined)
  const [deposit, setDeposit] = React.useState<Amount>(undefined)
  const [rate, setRate] = React.useState("")
  const [note, setNote] = React.useState("")
  const [touched, setTouched] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)
  const [preview, setPreview] = React.useState<LoanPreview | null>(null)
  const [previewError, setPreviewError] = React.useState<{ error: unknown } | null>(null)
  const [previewAttempt, setPreviewAttempt] = React.useState(0)

  const [shown, setShown] = React.useState(false)
  if (open && !shown) {
    setShown(true)
    setLender(loan?.lender ?? "")
    setReceived(loan?.received_day ?? todayOf())
    setPrincipal(loan?.principal)
    setCount(loan?.installment_count ?? 12)
    setAmount(loan?.installment_amount)
    setFirstDue(loan?.first_due_day ?? null)
    setFee(loan ? loan.upfront_fee : undefined)
    setDeposit(loan ? loan.deposit_amount : undefined)
    setRate(loan?.rate_bps != null ? String(loan.rate_bps / 100) : "")
    setNote(loan?.note ?? "")
    setTouched(false)
    setError(null)
    setPreview(null)
  }
  if (!open && shown) setShown(false)

  const locked = loan != null && loan.payment_count > 0
  const termsReady =
    typeof principal === "number" && principal > 0 && typeof amount === "number" && amount > 0 && firstDue != null && count >= 1 && count <= 360 &&
    fee !== null && deposit !== null
  const feeR = rialOf(fee)
  const depR = rialOf(deposit)

  // The preview: the server's answer for the typed terms, a moment after typing stops.
  React.useEffect(() => {
    if (!open || !termsReady || locked) return
    let cancelled = false
    const timer = setTimeout(() => {
      previewLoan({
        principal: principal as number,
        installment_count: count,
        installment_amount: amount as number,
        first_due_day: firstDue as string,
        upfront_fee: feeR,
        deposit_amount: depR,
        received_day: received,
      }).then(
        (p) => {
          if (cancelled) return
          setPreview(p)
          setPreviewError(null)
        },
        (error: unknown) => {
          if (cancelled) return
          setPreview(null)
          setPreviewError({ error })
        }
      )
    }, 350)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [open, termsReady, locked, principal, count, amount, firstDue, feeR, depR, received, previewAttempt])

  const bps = rateBps(rate)
  const lenderError = touched && lender.trim() === "" ? L.lenderRequired : null
  const termsError = touched && !locked && !termsReady ? L.invalidTerms : null
  const rateError = bps === undefined ? L.rateInvalid : null
  const close = () => {
    if (!busy) onClose()
  }
  const save = async () => {
    setTouched(true)
    setError(null)
    if (busy || lender.trim() === "" || bps === undefined) return
    if (!locked && (!termsReady || received == null)) return
    setBusy(true)
    try {
      if (loan) {
        const body: LoanUpdateBody = { lender: lender.trim(), rate_bps: bps, note: note.trim() || null }
        if (!locked) {
          Object.assign(body, {
            received_day: received,
            principal,
            installment_count: count,
            installment_amount: amount,
            first_due_day: firstDue,
            upfront_fee: feeR,
            deposit_amount: depR,
          })
        }
        await updateLoan(loan.id, body)
      } else {
        const body: LoanCreateBody = {
          lender: lender.trim(),
          received_day: received as string,
          principal: principal as number,
          installment_count: count,
          installment_amount: amount as number,
          first_due_day: firstDue as string,
          upfront_fee: feeR,
          deposit_amount: depR,
          rate_bps: bps,
          note: note.trim() || null,
        }
        await createLoan(body)
      }
      onSaved()
    } catch (e) {
      setError(errorLine(e, L.errorBody))
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={loan ? L.editTitle : L.newTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy} aria-busy={busy || undefined} onClick={() => void save()}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {L.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {L.cancel}
          </Btn>
        </>
      }
    >
      {error && <SaveError {...error} />}
      {locked && <InlineMessage severity="warn">{L.termsLocked}</InlineMessage>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-lender">{L.lenderField}</Label>
        <input id="loan-lender" dir="auto" value={lender} maxLength={120} onChange={(e) => setLender(e.target.value)} className={textInputClass(mobile, !!lenderError)} />
        {lenderError && <InlineMessage severity="error">{lenderError}</InlineMessage>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-received">{L.receivedField}</Label>
        <JalaliDatePicker id="loan-received" value={received} onChange={setReceived} maxDate={todayOf()} disabled={locked} className="w-full" />
        {!locked && !loan && <ClosedDayWarning day={feeR > 0 ? received : null} />}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-principal">{L.principalField}</Label>
        <MoneyInput id="loan-principal" value={principal} onValue={setPrincipal} allowEmpty disabled={locked} />
        <Help>{L.principalHelp}</Help>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="loan-count">{L.countField}</Label>
          <IntInput id="loan-count" value={count} onValue={setCount} disabled={locked} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="loan-amount">{L.amountField}</Label>
          <MoneyInput id="loan-amount" value={amount} onValue={setAmount} allowEmpty disabled={locked} />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-first">{L.firstDueField}</Label>
        <JalaliDatePicker id="loan-first" value={firstDue} onChange={setFirstDue} disabled={locked} className="w-full" />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-fee" optional>
          {L.feeField}
        </Label>
        <MoneyInput id="loan-fee" value={fee} onValue={setFee} allowEmpty disabled={locked} />
        <Help>{L.feeHelp}</Help>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-deposit" optional>
          {L.depositField}
        </Label>
        <MoneyInput id="loan-deposit" value={deposit} onValue={setDeposit} allowEmpty disabled={locked} />
        <Help>{L.depositHelp}</Help>
      </div>
      {termsError && <InlineMessage severity="error">{termsError}</InlineMessage>}

      {!locked && preview && (
        <div className="flex flex-col gap-2 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
          <b className="text-heading">{L.previewTitle}</b>
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-text-2">{L.intoBank}</span>
            <Money value={preview.received_into_bank} className="font-bold" />
          </div>
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-text-2">{L.totalInterest}</span>
            <Money value={preview.total_interest} className="font-bold" />
          </div>
          <Help>{L.totalInterestHelp}</Help>
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-text-2">{L.impliedRate}</span>
            <span className="font-bold tabular-nums">٪{ratePercent(preview.implied_annual_rate_bps)}</span>
          </div>
          <Collapsible label={L.showSchedule}>
            <ol className="flex flex-col gap-1 pt-2 text-xs">
              {preview.schedule.map((r) => (
                <li key={r.number} className="flex items-baseline justify-between gap-2">
                  <span className="text-text-3 tabular-nums">
                    {formatNumber(r.number)} · {formatJalali(r.due_day, "yyyy/MM/dd")}
                  </span>
                  <span className="flex gap-3">
                    <Money value={r.interest} unit={false} className="text-loss" />
                    <Money value={r.principal} unit={false} />
                  </span>
                </li>
              ))}
            </ol>
          </Collapsible>
          <Help>{L.previewNote}</Help>
        </div>
      )}
      {!locked && previewError && (
        <PreviewError error={previewError.error} onRetry={() => { setPreviewError(null); setPreviewAttempt((a) => a + 1) }} />
      )}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-rate" optional>
          {L.rateField}
        </Label>
        <input id="loan-rate" inputMode="decimal" dir="ltr" value={rate} onChange={(e) => setRate(e.target.value)} className={textInputClass(mobile, !!rateError)} />
        {rateError ? <InlineMessage severity="error">{rateError}</InlineMessage> : <Help>{L.rateHelp}</Help>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="loan-note" optional>
          {L.noteField}
        </Label>
        <input id="loan-note" dir="auto" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}
