import { Suspense } from "react"
import { RecordSale } from "@/components/record-sale/record-sale"

// /sales/new/?edit=N opens «ویرایش سفارش» (the old ?correct=N link opens it too); a query param, as for
// /orders/view/, since a static export has no dynamic routes. useSearchParams needs the Suspense.
export default function SalesNewPage() {
  return (
    <Suspense>
      <RecordSale />
    </Suspense>
  )
}
