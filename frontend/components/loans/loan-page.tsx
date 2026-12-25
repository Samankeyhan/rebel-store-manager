"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Banknote, ChevronRight, Loader2, Pencil } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { ConfirmDeleteDialog } from "@/components/common/confirm-delete-dialog"
import { Money } from "@/components/common/money"
import { RowMenu } from "@/components/common/row-menu"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Toast } from "@/components/common/toast"
import { useLoad } from "@/components/dashboard/use-dashboard-data"
import { JalaliDatePicker } from "@/components/jalali-date-picker"
import { DrawerShell, SaveError } from "@/components/products/drawer-shell"
import { Btn, Help, Label, cardClass } from "@/components/record-sale/primitives"
import { deleteLoan, deleteLoanPayment, getLoan, releaseLoanDeposit, type Loan, type LoanPayment } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { formatMoney } from "@/lib/money"
import { formatNumber, toPersianDigits } from "@/lib/persian-numbers"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { LoanChip, RowChip, errorLine, todayOf } from "./bits"
import { L } from "./copy"
import { LoanDialog } from "./loan-dialog"
import { PaymentDialog, type PaymentMode } from "./payment-dialog"
import { WriteBtn } from "@/components/common/write-only"

const day = (iso: string) => formatJalali(iso, "yyyy/MM/dd")

function Fact({ label, children, strong }: { label: string; children: React.ReactNode; strong?: boolean }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[11px] text-text-3">{label}</span>
      <span className={cn("text-sm", strong && "text-base font-bold text-heading")}>{children}</span>
    </div>
  )
}

/** «آزادسازی سپرده»: the day the bank gave the deposit back (an asset, no profit). */
function ReleaseDialog({
  loan,
  open,
  mobile,
  onClose,
  onDone,
}: {
  loan: Loan
  open: boolean
  mobile: boolean
  onClose: () => void
  onDone: () => void
}) {
  const [value, setValue] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)
  const [wasOpen, setWasOpen] = React.useState(false)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setValue(todayOf())
      setError(null)
    }
  }
  const save = async () => {
    if (!value || busy) return
    setBusy(true)
    setError(null)
    try {
      await releaseLoanDeposit(loan.id, value)
      onDone()
    } catch (e) {
      setError(errorLine(e, L.errorBody))
    } finally {
      setBusy(false)
    }
  }
  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && !busy && onClose()}
      mobile={mobile}
      title={L.releaseTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy || !value} onClick={() => void save()}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {L.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={onClose}>
            {L.cancel}
          </Btn>
        </>
      }
    >
      {error && <SaveError {...error} />}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="rel-day">{L.releaseDay}</Label>
        <JalaliDatePicker id="rel-day" value={value} onChange={setValue} maxDate={todayOf()} className="w-full" />
        <Help>{L.depositHelp}</Help>
      </div>
    </DrawerShell>
  )
}

/** One loan: its terms, the schedule (paid / due soon / overdue / future), the payments and the actions (accounting-rules §27). */
export function LoanPage() {
  useCurrency()
  const mobile = useIsMobile()
  const router = useRouter()
  const params = useSearchParams()
  const id = Number(params.get("id"))
  const valid = Number.isInteger(id) && id > 0
  const loan = useLoad("LOAN", valid ? `loan-${id}` : null, () => getLoan(id))

  const [editing, setEditing] = React.useState(false)
  const [paying, setPaying] = React.useState<PaymentMode | null>(null)
  const [releasing, setReleasing] = React.useState(false)
  const [deletingPayment, setDeletingPayment] = React.useState<LoanPayment | null>(null)
  const [deletingLoan, setDeletingLoan] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [deleteError, setDeleteError] = React.useState<string | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  const back = (
    <Link href="/loans" className="inline-flex w-fit items-center gap-1 text-[13px] text-text-2 hover:underline">
      <ChevronRight className="size-4 rtl:rotate-180" aria-hidden />
      {L.back}
    </Link>
  )
  if (!valid) return <StateShell icon={Banknote} mobile={mobile} title={L.notFoundTitle} body={L.notFoundBody} />
  if (loan.status === "loading") return <LoadingBlock mobile={mobile} label={L.loadingAria} />
  if (loan.status === "error")
    return loan.code === "LOAN_404" ? (
      <div className="flex flex-col gap-3">
        {back}
        <StateShell icon={Banknote} mobile={mobile} title={L.notFoundTitle} body={L.notFoundBody} />
      </div>
    ) : (
      <ErrorBlock title={L.errorTitle} body={L.errorBody} retry={L.retry} onRetry={loan.retry} mobile={mobile} />
    )

  const data = loan.data
  const open = data.status === "OPEN"
  const refreshed = (message: string) => {
    setToast(message)
    loan.retry()
  }
  const confirmDeletePayment = async () => {
    if (!deletingPayment) return
    setBusy(true)
    setDeleteError(null)
    try {
      await deleteLoanPayment(deletingPayment.id)
      setDeletingPayment(null)
      refreshed(L.toastPaymentDeleted)
    } catch (e) {
      setDeleteError(errorLine(e, L.errorBody).message)
    } finally {
      setBusy(false)
    }
  }
  const confirmDeleteLoan = async () => {
    setBusy(true)
    setDeleteError(null)
    try {
      await deleteLoan(data.id)
      router.push("/loans")
    } catch (e) {
      setDeleteError(errorLine(e, L.errorBody).message)
      setBusy(false)
    }
  }
  const kindText = (p: LoanPayment) => (p.kind === "EXTRA" ? L.kindExtra : L.kindInstallment)

  return (
    <div className={cn("flex flex-col", mobile ? "gap-3 pb-6" : "gap-5")}>
      {back}
      <section className={cn(cardClass, "flex flex-col gap-4 px-4 py-4")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h2 dir="auto" className="text-lg font-bold text-heading">
              <ItemName>{data.lender}</ItemName>
            </h2>
            <span className="flex items-center gap-2 text-xs text-text-3">
              <LoanChip status={data.status} />
              {L.received}: {day(data.received_day)} ·{" "}
              {L.installmentsOf(toPersianDigits(data.installments_paid), toPersianDigits(data.installment_count))}
            </span>
            {data.note && (
              <span dir="auto" className="text-xs text-text-2">
                <ItemName>{data.note}</ItemName>
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {open && (
              <>
                <WriteBtn variant="primary" size={mobile ? "lg" : "md"} onClick={() => setPaying({ kind: "INSTALLMENT" })}>
                  {L.payNext}
                </WriteBtn>
                <WriteBtn size={mobile ? "lg" : "md"} onClick={() => setPaying({ kind: "EXTRA" })}>
                  {L.payExtra}
                </WriteBtn>
              </>
            )}
            <WriteBtn size={mobile ? "lg" : "md"} onClick={() => setEditing(true)}>
              <Pencil className="size-4" aria-hidden />
              {L.edit}
            </WriteBtn>
          </div>
        </div>
        <div className={cn("grid gap-4", mobile ? "grid-cols-2" : "grid-cols-4")}>
          <Fact label={L.remainingLabel} strong>
            <Money value={data.remaining_principal} />
          </Fact>
          <Fact label={L.principal}>
            <Money value={data.principal} />
          </Fact>
          <Fact label={L.intoBankLabel}>
            <Money value={data.received_into_bank} />
          </Fact>
          <Fact label={L.interestPaid}>
            <Money value={data.interest_paid} />
          </Fact>
          <Fact label={L.interestTotal}>
            <Money value={data.total_interest} />
          </Fact>
          <Fact label={L.amountField}>
            <Money value={data.installment_amount} />
          </Fact>
          {data.upfront_fee > 0 && (
            <Fact label={L.feeLabel}>
              <Money value={data.upfront_fee} />
            </Fact>
          )}
          {data.deposit_amount > 0 && (
            <Fact label={L.depositLabel}>
              <span className="flex flex-wrap items-center gap-2">
                <Money value={data.deposit_amount} />
                <span className="text-xs text-text-3">
                  {data.deposit_released_day ? L.depositReleasedOn(day(data.deposit_released_day)) : L.depositHeld}
                </span>
                {data.deposit_released_day ? (
                  <WriteBtn size="sm" variant="ghost" onClick={() => void releaseLoanDeposit(data.id, null).then(() => refreshed(L.toastDepositReleased))}>
                    {L.undoRelease}
                  </WriteBtn>
                ) : (
                  <WriteBtn size="sm" onClick={() => setReleasing(true)}>
                    {L.releaseDeposit}
                  </WriteBtn>
                )}
              </span>
            </Fact>
          )}
        </div>
      </section>

      <section className={cn(cardClass, "flex flex-col gap-3 px-4 py-4")}>
        <h3 className="text-sm font-bold text-heading">{L.scheduleTitle}</h3>
        <Help>{L.scheduleHelp}</Help>
        {mobile ? (
          <ul className="flex flex-col gap-2">
            {data.schedule.map((r) => (
              <li key={r.number} className="flex flex-col gap-1 rounded-[10px] bg-surface-2 px-3 py-2.5 text-[13px]">
                <span className="flex items-center justify-between gap-2">
                  <b>
                    {L.colNo} {formatNumber(r.number)} · {day(r.due_day)}
                  </b>
                  <RowChip status={r.status} />
                </span>
                <span className="flex justify-between">
                  <span className="text-text-2">{L.colAmount}</span>
                  <Money value={r.amount} />
                </span>
                <span className="flex justify-between text-xs text-text-3">
                  <span>
                    {L.colInterest}: <Money value={r.interest} />
                  </span>
                  <span>
                    {L.colPrincipal}: <Money value={r.principal} />
                  </span>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-xs text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:px-3 [&>th]:text-start [&>th]:font-semibold">
                  <th>{L.colNo}</th>
                  <th>{L.colDue}</th>
                  <th>{L.colAmount}</th>
                  <th>{L.colInterest}</th>
                  <th>{L.colPrincipal}</th>
                  <th>{L.colAfter}</th>
                  <th>{L.colStatus}</th>
                </tr>
              </thead>
              <tbody>
                {data.schedule.map((r) => (
                  <tr key={r.number} className="[&>td]:h-11 [&>td]:border-b [&>td]:border-border [&>td]:px-3">
                    <td className="tabular-nums">{toPersianDigits(r.number)}</td>
                    <td className="whitespace-nowrap tabular-nums">{day(r.due_day)}</td>
                    <td>
                      <Money value={r.amount} />
                    </td>
                    <td>
                      <Money value={r.interest} />
                    </td>
                    <td>
                      <Money value={r.principal} />
                    </td>
                    <td>
                      <Money value={r.remaining_after} />
                    </td>
                    <td>
                      <RowChip status={r.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={cn(cardClass, "flex flex-col gap-3 px-4 py-4")}>
        <h3 className="text-sm font-bold text-heading">{L.paymentsTitle}</h3>
        {data.payments.length === 0 ? (
          <p className="text-[13px] text-text-3">{L.noPayments}</p>
        ) : (
          <ul className="flex flex-col">
            {data.payments.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-2 border-b border-border py-2.5 last:border-b-0">
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="text-sm font-bold">
                    {day(p.payment_day)} · {kindText(p)}
                  </span>
                  <span className="text-xs text-text-3">
                    {L.colPrincipal}: <Money value={p.principal_part} /> · {L.colInterest}: <Money value={p.interest_part} />
                    {p.interest_expense_id != null && ` · ${L.expenseNote}`}
                  </span>
                  {p.note && (
                    <span dir="auto" className="text-xs text-text-2">
                      <ItemName>{p.note}</ItemName>
                    </span>
                  )}
                </span>
                <span className="flex shrink-0 items-center gap-1">
                  <Money value={p.amount} className="text-sm font-bold" />
                  <RowMenu onEdit={() => setPaying({ kind: "EDIT", payment: p })} onDelete={() => setDeletingPayment(p)} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {data.payment_count === 0 && (
        <div>
          <WriteBtn variant="ghost" className="text-loss" onClick={() => setDeletingLoan(true)}>
            {L.deleteLoan}
          </WriteBtn>
        </div>
      )}

      <LoanDialog
        open={editing}
        loan={data}
        mobile={mobile}
        onClose={() => setEditing(false)}
        onSaved={() => {
          setEditing(false)
          refreshed(L.toastLoanUpdated)
        }}
      />
      <PaymentDialog
        loan={data}
        mode={paying}
        mobile={mobile}
        onClose={() => setPaying(null)}
        onSaved={(edited) => {
          setPaying(null)
          refreshed(edited ? L.toastPaymentUpdated : L.toastPaymentSaved)
        }}
      />
      <ReleaseDialog
        loan={data}
        open={releasing}
        mobile={mobile}
        onClose={() => setReleasing(false)}
        onDone={() => {
          setReleasing(false)
          refreshed(L.toastDepositReleased)
        }}
      />
      <ConfirmDeleteDialog
        open={deletingPayment != null}
        title={L.deletePayment}
        lines={deletingPayment ? L.deletePaymentLines(day(deletingPayment.payment_day), formatMoneyText(deletingPayment.amount)) : []}
        confirmLabel={L.remove}
        busy={busy}
        error={deleteError}
        onConfirm={() => void confirmDeletePayment()}
        onClose={() => {
          setDeletingPayment(null)
          setDeleteError(null)
        }}
      />
      <ConfirmDeleteDialog
        open={deletingLoan}
        title={L.deleteLoanTitle}
        lines={[...L.deleteLoanLines(data.lender)]}
        confirmLabel={L.deleteLoan}
        busy={busy}
        error={deleteError}
        onConfirm={() => void confirmDeleteLoan()}
        onClose={() => {
          setDeletingLoan(false)
          setDeleteError(null)
        }}
      />
      {toast && <Toast title={toast} closeLabel={L.close} onClose={closeToast} />}
    </div>
  )
}

function formatMoneyText(rial: number): string {
  return formatMoney(rial)
}
