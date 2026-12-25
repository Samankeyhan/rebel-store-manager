"use client"

import Link from "next/link"
import { Landmark } from "lucide-react"
import { useLoad } from "@/components/dashboard/use-dashboard-data"
import { btnClass } from "@/components/record-sale/primitives"
import { getBankBalances } from "@/lib/api"
import { cn } from "@/lib/utils"
import { C, monthTitle } from "./copy"
import { WriteOnly } from "@/components/common/write-only"

/**
 * «موجودی بانک پایان <ماه> ثبت نشده» on the dashboard, linking to that month's entry on «نقدینگی». Nothing while it
 * loads, when nothing is missing, or when the request fails: it is a reminder, not a figure the dashboard depends on.
 */
export function BankReminder({ mobile }: { mobile: boolean }) {
  const banks = useLoad("BANK", "bank-balances", getBankBalances)
  if (banks.status !== "ready" || !banks.data.missing_month) return null
  const month = banks.data.missing_month
  return (
    <div role="status" className={cn("flex items-center gap-3 rounded-xl bg-warn-soft px-4 py-3 text-[13.5px]", mobile && "flex-col items-stretch")}>
      <div className="flex grow items-center gap-3">
        <Landmark className="size-5 shrink-0 text-warn" aria-hidden />
        <span className="font-semibold text-heading">{C.reminder(monthTitle(month))}</span>
      </div>
      <WriteOnly>
        <Link
          href={`/cash-position?enter=${month.jalali_year}-${month.jalali_month}`}
          className={btnClass("outline", mobile ? "lg" : "sm", "shrink-0")}
        >
          {C.reminderCta}
        </Link>
      </WriteOnly>
    </div>
  )
}
