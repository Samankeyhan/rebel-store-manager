import { Suspense } from "react"
import { CashPositionPage } from "@/components/cash-position/cash-position-page"

export default function Page() {
  // useSearchParams needs a Suspense boundary in a static export.
  return (
    <Suspense>
      <CashPositionPage />
    </Suspense>
  )
}
