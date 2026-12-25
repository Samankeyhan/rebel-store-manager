"use client"

// writes: opened only from components/cash-position/cash-position-page.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Help, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import { ApiError, saveBankBalance, type BankMonth } from "@/lib/api"
import { C, monthTitle } from "./copy"

/** The error line of a failed save: the one expected refusal in Persian, else the server's text. */
function saveErrorOf(e: unknown): { message: string; code: string } {
  if (!(e instanceof ApiError)) return { message: String(e), code: "UNKNOWN" }
  if (e.code === "BANK_MONTH_NOT_ENDED") return { message: C.notEnded, code: e.code }
  return { message: e.status === 0 ? C.errorBody : e.message, code: e.status === 0 ? "NET_TIMEOUT" : (e.code ?? `BANK_${e.status}`) }
}

/** «ثبت موجودی بانک» for one ended month: one amount (integer Rial, 0 or more) and a note. Saving again changes both. */
export function BankDialog({
  month,
  mobile,
  onClose,
  onSaved,
}: {
  month: BankMonth | null
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  /** Integer Rial; undefined = empty; null = text that gives no exact amount. */
  const [amount, setAmount] = React.useState<number | null | undefined>(undefined)
  const [note, setNote] = React.useState("")
  const [touched, setTouched] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)

  // Keep the last month while the drawer animates closed; reset on open.
  const [shown, setShown] = React.useState<BankMonth | null>(null)
  if (month && month !== shown) {
    setShown(month)
    setAmount(month.entry ? month.entry.amount : undefined)
    setNote(month.entry?.note ?? "")
    setTouched(false)
    setError(null)
  }
  const m = month ?? shown
  if (!m) return null

  const amountError = amount === undefined && touched ? C.amountRequired : null
  const close = () => {
    if (!busy) onClose()
  }
  const save = async () => {
    setTouched(true)
    setError(null)
    if (busy || amount == null) return
    setBusy(true)
    try {
      await saveBankBalance(m.jalali_year, m.jalali_month, amount, note.trim() || null)
      onSaved()
    } catch (e) {
      setError(saveErrorOf(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={month != null}
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={C.dialogTitle(monthTitle(m))}
      busy={busy}
      footer={
        <>
          <Btn
            variant="primary"
            size={mobile ? "lg" : "md"}
            className={mobile ? "grow" : undefined}
            disabled={busy || amount === null}
            aria-busy={busy || undefined}
            onClick={() => void save()}
          >
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {C.cancel}
          </Btn>
        </>
      }
    >
      {error && <SaveError {...error} />}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="bank-amount">{C.amount}</Label>
        <MoneyInput
          id="bank-amount"
          allowEmpty
          value={amount}
          onValue={(n) => setAmount(n)}
          tone={amountError ? "error" : null}
          aria-invalid={!!amountError || undefined}
          className={mobile ? "h-12" : undefined}
        />
        {amountError ? <InlineMessage severity="error">{amountError}</InlineMessage> : <Help>{C.amountHelp(m.balance_day)}</Help>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="bank-note" optional>
          {C.note}
        </Label>
        <input id="bank-note" dir="auto" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
    </DrawerShell>
  )
}
