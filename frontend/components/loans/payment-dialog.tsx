"use client"

// writes: opened only from components/loans/loan-page.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { ClosedDayWarning } from "@/components/common/closed-day-warning"
import { Collapsible } from "@/components/common/collapsible"
import { Money } from "@/components/common/money"
import { JalaliDatePicker } from "@/components/jalali-date-picker"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Help, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import {
  createLoanPayment,
  suggestLoanPayment,
  updateLoanPayment,
  type Loan,
  type LoanPayment,
} from "@/lib/api"
import { formatNumber } from "@/lib/persian-numbers"
import { errorLine, todayOf } from "./bits"
import { L } from "./copy"

type Amount = number | null | undefined

/** What the dialog is for: the next installment, an early repayment, or an existing payment. */
export type PaymentMode = { kind: "INSTALLMENT" | "EXTRA" } | { kind: "EDIT"; payment: LoanPayment }

/**
 * «پرداخت قسط» / «بازپرداخت زودتر» / «ویرایش پرداخت». One click on the next installment fills the amount and the split from the
 * server; the amount and day can change (the split is asked again), and «ویرایش تفکیک» takes the bank's own principal and interest.
 * The client only adds the two parts; the split itself is the server's.
 */
export function PaymentDialog({
  loan,
  mode,
  mobile,
  onClose,
  onSaved,
}: {
  loan: Loan
  mode: PaymentMode | null
  mobile: boolean
  onClose: () => void
  onSaved: (edited: boolean) => void
}) {
  const [day, setDay] = React.useState<string | null>(null)
  const [amount, setAmount] = React.useState<Amount>(undefined)
  const [principalPart, setPrincipalPart] = React.useState<Amount>(undefined)
  const [interestPart, setInterestPart] = React.useState<Amount>(undefined)
  const [manual, setManual] = React.useState(false)
  const [number, setNumber] = React.useState<number | null>(null)
  const [note, setNote] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)
  const [asked, setAsked] = React.useState(false) // the first suggestion has arrived
  const [lastAsked, setLastAsked] = React.useState<number | null>(null) // the amount whose split is on screen

  // A new open: reset from the payment, or ask for the suggestion.
  const [shownMode, setShownMode] = React.useState<PaymentMode | null>(null)
  if (mode !== shownMode) {
    setShownMode(mode)
    setManual(false)
    setError(null)
    setNote(mode?.kind === "EDIT" ? (mode.payment.note ?? "") : "")
    setNumber(null)
    if (mode?.kind === "EDIT") {
      setDay(mode.payment.payment_day)
      setAmount(mode.payment.amount)
      setPrincipalPart(mode.payment.principal_part)
      setInterestPart(mode.payment.interest_part)
      setLastAsked(mode.payment.amount)
      setAsked(true)
    } else if (mode) {
      setDay(todayOf())
      setAmount(undefined)
      setPrincipalPart(undefined)
      setInterestPart(undefined)
      setLastAsked(null)
      setAsked(false)
    }
  }
  const m = mode ?? shownMode
  const editing = m?.kind === "EDIT" ? m.payment : null
  const kind = m ? (m.kind === "EDIT" ? m.payment.kind : m.kind) : "INSTALLMENT"

  // First suggestion of a new payment (no amount asked: the next installment as scheduled, the day = its due day or today).
  React.useEffect(() => {
    if (!mode || mode.kind === "EDIT") return
    let cancelled = false
    suggestLoanPayment(loan.id, { kind: mode.kind }).then(
      (s) => {
        if (cancelled) return
        setDay(s.payment_day)
        setAmount(s.amount)
        setPrincipalPart(s.principal_part)
        setInterestPart(s.interest_part)
        setNumber(s.number)
        setLastAsked(s.amount)
        setAsked(true)
      },
      () => !cancelled && setAsked(true)
    )
    return () => {
      cancelled = true
    }
  }, [mode, loan.id])

  // A typed amount (not manual) gets its split from the server again.
  const amountKey = typeof amount === "number" ? amount : null
  React.useEffect(() => {
    if (!m || !asked || manual || amountKey === null || amountKey <= 0) return
    if (lastAsked === amountKey) return
    let cancelled = false
    const timer = setTimeout(() => {
      suggestLoanPayment(loan.id, { kind, amount: amountKey }).then(
        (s) => {
          if (cancelled) return
          setLastAsked(amountKey)
          setPrincipalPart(s.principal_part)
          setInterestPart(s.interest_part)
        },
        () => {}
      )
    }, 300)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [m, asked, manual, amountKey, kind, loan.id, lastAsked])

  if (!m) return null

  const principalOk = typeof principalPart === "number"
  const interestOk = typeof interestPart === "number"
  const total = manual ? (principalOk ? principalPart : 0) + (interestOk ? interestPart : 0) : (amountKey ?? 0)
  // Other payments' principal (the edited one is not counted twice).
  const otherPrincipal = loan.principal_paid - (editing?.principal_part ?? 0)
  const left = loan.principal - otherPrincipal - (principalOk ? principalPart : 0)
  const tooMuch = principalOk && left < 0
  const partsInvalid = principalPart === null || interestPart === null
  const sumOf = (principalOk ? principalPart : 0) + (interestOk ? interestPart : 0)
  const canSave = !busy && asked && day != null && !partsInvalid && principalOk && interestOk && sumOf > 0 && !tooMuch && (manual || amountKey !== null)
  const close = () => {
    if (!busy) onClose()
  }
  const save = async () => {
    if (!canSave || day == null) return
    setBusy(true)
    setError(null)
    try {
      if (editing) {
        await updateLoanPayment(editing.id, {
          payment_day: day,
          principal_part: principalPart as number,
          interest_part: interestPart as number,
          note: note.trim() || null,
        })
      } else {
        await createLoanPayment(loan.id, {
          payment_day: day,
          kind,
          principal_part: principalPart as number,
          interest_part: interestPart as number,
          note: note.trim() || null,
        })
      }
      onSaved(editing != null)
    } catch (e) {
      setError(errorLine(e, L.errorBody))
    } finally {
      setBusy(false)
    }
  }
  const title = editing ? L.payTitleEdit : kind === "EXTRA" ? L.payTitleExtra : L.payTitleInstallment(number, formatNumber)

  return (
    <DrawerShell
      open={mode != null}
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={title}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={!canSave} aria-busy={busy || undefined} onClick={() => void save()}>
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
      {kind === "EXTRA" && !editing && <Help>{L.extraHelp}</Help>}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="lp-day">{L.payDay}</Label>
        <JalaliDatePicker id="lp-day" value={day} onChange={setDay} maxDate={todayOf()} className="w-full" />
        {day && loan.received_day > day && <InlineMessage severity="error">{L.beforeReceived}</InlineMessage>}
        {(!editing || editing.interest_part > 0 || (interestOk && interestPart > 0)) && <ClosedDayWarning day={interestOk && interestPart > 0 ? day : null} />}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="lp-amount">{L.payAmount}</Label>
        {manual ? (
          <Money value={total} className="text-base font-bold" />
        ) : (
          <MoneyInput
            id="lp-amount"
            allowEmpty
            value={amount}
            onValue={(n) => {
              setAmount(n)
              if (n == null) {
                setPrincipalPart(kind === "EXTRA" ? n : principalPart)
              } else if (kind === "EXTRA") {
                setPrincipalPart(n)
                setInterestPart(0)
              }
            }}
            disabled={!asked}
          />
        )}
        <Help>{L.payAmountHelp}</Help>
      </div>
      <div className="rounded-[10px] bg-surface-2 px-3 py-3">
        <Collapsible label={L.splitTitle} onFirstOpen={() => setManual(true)}>
          <div className="flex flex-col gap-3 pt-3">
            <Help>{L.splitHelp}</Help>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="lp-principal">{L.principalPart}</Label>
              <MoneyInput id="lp-principal" value={principalPart} onValue={setPrincipalPart} allowEmpty />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="lp-interest">{L.interestPart}</Label>
              <MoneyInput id="lp-interest" value={interestPart} onValue={setInterestPart} allowEmpty />
            </div>
          </div>
        </Collapsible>
        {!manual && principalOk && interestOk && (
          <div className="mt-2 flex flex-col gap-1 text-[13px]">
            <span className="flex justify-between gap-3">
              <span className="text-text-2">{L.principalPart}</span>
              <Money value={principalPart} />
            </span>
            <span className="flex justify-between gap-3">
              <span className="text-text-2">{L.interestPart}</span>
              <Money value={interestPart} />
            </span>
          </div>
        )}
        {principalOk && (
          <div className="mt-2 flex justify-between gap-3 text-[13px]">
            <span className="text-text-2">{L.afterPay}</span>
            <Money value={Math.max(left, 0)} className="font-bold" />
          </div>
        )}
        {tooMuch && <InlineMessage severity="error">{L.principalTooMuch}</InlineMessage>}
        {partsInvalid && <InlineMessage severity="error">{L.partsInvalid}</InlineMessage>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="lp-note" optional>
          {L.noteField2}
        </Label>
        <input id="lp-note" dir="auto" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}
