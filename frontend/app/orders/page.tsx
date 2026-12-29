import { Suspense } from "react"
import { OrdersPage } from "@/components/orders/list/orders-page"

// useSearchParams needs a Suspense boundary in a static export.
export default function Page() {
  return (
    <Suspense>
      <OrdersPage />
    </Suspense>
  )
}
