import { StatusBadge } from "@/components/common/status"
import { PaymentBadge } from "./bits"

/**
 * The status of an order in a list: a consignment sale shows what its consignee has paid of it («پرداخت‌نشده» / «پرداخت بخشی» /
 * «پرداخت‌شده», from the API's `consignment_payment`) instead of the order status, which is «در انتظار» for every one of
 * them; a voided one keeps «باطل‌شده». Every other order shows its own status.
 */
export function OrderStatusBadge({
  order,
  className,
}: {
  order: { status: string; channel: string; consignment_payment?: { status: "UNPAID" | "PARTIAL" | "PAID" } | null }
  className?: string
}) {
  if (order.channel === "CONSIGNMENT" && order.status !== "VOIDED" && order.consignment_payment) {
    return <PaymentBadge status={order.consignment_payment.status} className={className} />
  }
  return <StatusBadge status={order.status} className={className} />
}
