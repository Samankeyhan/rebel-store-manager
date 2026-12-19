"use client"

import Link from "next/link"
import { L } from "./copy"

/** The «از وام» chip that replaces the edit menu of an expense made by a loan (its fee or interest): it changes only on the loan. */
export function LoanLink({ id }: { id: number }) {
  return (
    <Link
      href={`/loans/view?id=${id}`}
      title={L.fromLoanTitle}
      className="inline-flex h-6 items-center rounded-md bg-info-soft px-2 text-xs font-semibold whitespace-nowrap text-info hover:underline"
    >
      {L.fromLoan}
    </Link>
  )
}
