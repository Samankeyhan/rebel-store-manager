"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { Banknote } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Toast } from "@/components/common/toast"
import { useLoad } from "@/components/dashboard/use-dashboard-data"
import { cardClass } from "@/components/record-sale/primitives"
import { getLoans, type LoanSummary } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { LoanChip, RowChip } from "./bits"
import { L } from "./copy"
import { LoanDialog } from "./loan-dialog"
import { WriteBtn } from "@/components/common/write-only"

const loanHref = (id: number) => `/loans/view?id=${id}`

function NextDue({ loan }: { loan: LoanSummary }) {
  const next = loan.next_due
  if (loan.status !== "OPEN" || !next) return <span className="text-text-3">{L.none}</span>
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span className="tabular-nums">{formatJalali(next.due_day, "yyyy/MM/dd")}</span>
      <Money value={next.amount} />
      {next.status !== "FUTURE" && <RowChip status={next.status} />}
    </span>
  )
}

/** «وام‌ها»: every loan with what was paid, what is still owed and the next installment (accounting-rules §27). */
export function LoansPage() {
  useCurrency()
  const mobile = useIsMobile()
  const loans = useLoad("LOANS", "loans", getLoans)
  const [creating, setCreating] = React.useState(false)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  if (loans.status === "loading") return <LoadingBlock mobile={mobile} label={L.loadingAria} />
  if (loans.status === "error")
    return <ErrorBlock title={L.errorTitle} body={L.errorBody} retry={L.retry} onRetry={loans.retry} mobile={mobile} />

  const rows = loans.data
  const owed = rows.reduce((sum, r) => sum + r.remaining_principal, 0)
  return (
    <div className={cn("flex flex-col", mobile ? "gap-3 pb-6" : "gap-5")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[640px] text-sm text-text-2">{L.intro}</p>
        <WriteBtn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "w-full" : undefined} onClick={() => setCreating(true)}>
          {L.newLoan}
        </WriteBtn>
      </div>

      {rows.length === 0 ? (
        <StateShell icon={Banknote} mobile={mobile} title={L.emptyTitle} body={L.emptyBody} />
      ) : (
        <>
          <section className={cn(cardClass, "flex items-baseline justify-between gap-3 px-4 py-3.5")}>
            <span className="text-[13px] text-text-2">{L.totalOwed}</span>
            <Money value={owed} className="text-lg font-bold text-heading" />
          </section>
          {mobile ? (
            <ul className="flex flex-col gap-2" aria-label={L.listAria}>
              {rows.map((r) => (
                <li key={r.id}>
                  <Link href={loanHref(r.id)} className={cn(cardClass, "flex flex-col gap-2 px-4 py-3.5")}>
                    <span className="flex items-center justify-between gap-2">
                      <b dir="auto" className="min-w-0 text-sm text-heading">
                        <ItemName>{r.lender}</ItemName>
                      </b>
                      <LoanChip status={r.status} />
                    </span>
                    <span className="text-xs text-text-3">
                      {L.received}: {formatJalali(r.received_day, "yyyy/MM/dd")} · {L.principal}: <Money value={r.principal} />
                    </span>
                    <span className="flex items-baseline justify-between text-[13px]">
                      <span className="text-text-2">{L.remaining}</span>
                      <Money value={r.remaining_principal} className="font-bold" />
                    </span>
                    <span className="text-xs text-text-2">
                      {L.nextDue}: <NextDue loan={r} />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <div className={cn(cardClass, "overflow-x-auto")}>
              <table className="w-full border-collapse text-sm" aria-label={L.listAria}>
                <thead>
                  <tr className="text-start text-xs text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:px-4 [&>th]:text-start [&>th]:font-semibold">
                    <th>{L.lender}</th>
                    <th>{L.received}</th>
                    <th>{L.principal}</th>
                    <th>{L.paid}</th>
                    <th>{L.remaining}</th>
                    <th>{L.nextDue}</th>
                    <th>{L.status}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="hover:[&>td]:bg-surface-2 [&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-4">
                      <td>
                        <Link href={loanHref(r.id)} dir="auto" className="font-bold text-heading hover:underline">
                          <ItemName truncate>{r.lender}</ItemName>
                        </Link>
                      </td>
                      <td className="whitespace-nowrap text-text-2 tabular-nums">{formatJalali(r.received_day, "yyyy/MM/dd")}</td>
                      <td>
                        <Money value={r.principal} />
                      </td>
                      <td>
                        <Money value={r.principal_paid} />
                      </td>
                      <td className="font-bold">
                        <Money value={r.remaining_principal} />
                      </td>
                      <td>
                        <NextDue loan={r} />
                      </td>
                      <td>
                        <LoanChip status={r.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      <LoanDialog
        open={creating}
        loan={null}
        mobile={mobile}
        onClose={() => setCreating(false)}
        onSaved={() => {
          setCreating(false)
          setToast(L.toastLoanSaved)
          loans.retry()
        }}
      />
      {toast && <Toast title={toast} closeLabel={L.close} onClose={closeToast} />}
    </div>
  )
}
