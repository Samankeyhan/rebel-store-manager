import { Suspense } from "react"
import { PartnerView } from "@/components/partners/partner-view"

export default function Page() {
  // useSearchParams needs a Suspense boundary in a static export.
  return (
    <Suspense>
      <PartnerView />
    </Suspense>
  )
}
