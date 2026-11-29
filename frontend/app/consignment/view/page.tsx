import { Suspense } from "react"
import { ConsigneePage } from "@/components/consignment/consignee-page"

// /consignment/view/?id=N: one consignee; a query param, as for /orders/view/.
export default function ConsigneeViewPage() {
  return (
    <Suspense>
      <ConsigneePage />
    </Suspense>
  )
}
