import { Suspense } from "react"
import { LoanPage } from "@/components/loans/loan-page"

// /loans/view/?id=N: one loan; a query param, as for /orders/view/.
export default function LoanViewPage() {
  return (
    <Suspense>
      <LoanPage />
    </Suspense>
  )
}
