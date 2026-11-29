import { Suspense } from "react"
import { HandoverPage } from "@/components/consignment/handover-page"

// /consignment/handover/?id=N: one hand-over; a query param, as for /orders/view/.
export default function HandoverViewPage() {
  return (
    <Suspense>
      <HandoverPage />
    </Suspense>
  )
}
