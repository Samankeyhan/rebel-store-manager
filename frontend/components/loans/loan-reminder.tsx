"use client"

import Link from "next/link"
import { Banknote } from "lucide-react"
import { useLoad } from "@/components/dashboard/use-dashboard-data"
import { btnClass } from "@/components/record-sale/primitives"
import { getLoansDue } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { formatNumber } from "@/lib/persian-numbers"
import { cn } from "@/lib/utils"
import { L } from "./copy"

/**
 * An installment overdue or due within 3 days, one line per loan, on the dashboard. Nothing while it loads, when nothing is
 * due or when the request fails: a reminder, not a figure the dashboard depends on.
 */
export function LoanReminder({ mobile }: { mobile: boolean }) {
  const due = useLoad("LOANDUE", "loans-due", getLoansDue)
  if (due.status !== "ready" || due.data.length === 0) return null
  return (
    <>
      {due.data.map((r) => {
        const text = (r.overdue ? L.reminderOverdue : L.reminderSoon)(r.lender, formatNumber(r.number), formatJalali(r.due_day, "yyyy/MM/dd"))
        return (
          <div
            key={r.loan_id}
            role="status"
            className={cn("flex items-center gap-3 rounded-xl px-4 py-3 text-[13.5px]", r.overdue ? "bg-loss-soft" : "bg-warn-soft", mobile && "flex-col items-stretch")}
          >
            <div className="flex grow items-center gap-3">
              <Banknote className={cn("size-5 shrink-0", r.overdue ? "text-loss" : "text-warn")} aria-hidden />
              <span dir="auto" className="font-semibold text-heading">
                {text}
              </span>
            </div>
            <Link href={`/loans/view?id=${r.loan_id}`} className={btnClass("outline", mobile ? "lg" : "sm", "shrink-0")}>
              {L.reminderCta}
            </Link>
          </div>
        )
      })}
    </>
  )
}
