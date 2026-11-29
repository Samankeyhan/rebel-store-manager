import { Suspense } from "react"
import { HandoverForm } from "@/components/consignment/handover-form"

// /consignment/new/?consignee=N: «تحویل امانی»; the consignee is preselected from a query param (a static export has no dynamic routes).
export default function NewHandoverPage() {
  return (
    <Suspense>
      <HandoverForm />
    </Suspense>
  )
}
