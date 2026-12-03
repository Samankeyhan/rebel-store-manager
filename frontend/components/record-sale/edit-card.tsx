"use client"

import * as React from "react"
import Link from "next/link"
import { PencilLine, TriangleAlert } from "lucide-react"
import { D } from "@/components/orders/copy"
import type { OrderDetail } from "@/lib/api"
import { isWaiting } from "@/lib/order-edit"
import { cn } from "@/lib/utils"
import { T } from "./copy"
import { Alert, InlineMessage, btnClass, cardClass } from "./primitives"

/**
 * «ویرایش سفارش» (/sales/new/?edit=<id>): on top of the record-sale form, what the page changes (the order is
 * edited in place, its invoice number stays) and why some fields are read-only for this order. Accounting
 * rules section 20, "Light edit" and "Edit: lines and kit".
 */
export function EditCard({ detail, mobile }: { detail: OrderDetail; mobile: boolean }) {
  const order = detail.order
  const lock = order.settlement_id != null ? D.editLockedSettled : D.editLockedStatus
  const waiting = isWaiting(order)
  const moneyOpen =
    ["PENDING", "PAID", "COMPLETED"].includes(order.status) && (order.stock_committed === 1 || waiting) && order.settlement_id == null
  return (
    <section
      aria-labelledby="edit-title"
      className={cn(cardClass, "flex flex-col gap-3 border-heading/30", mobile ? "p-3.5" : "px-5 py-4")}
    >
      <h2 id="edit-title" className="flex items-center gap-2 text-[15px] font-bold text-heading">
        <PencilLine className="size-4" aria-hidden />
        <span>
          {T.editTitle}{" "}
          <span dir="ltr" className="font-mono">
            {order.invoice_number ?? ""}
          </span>
        </span>
      </h2>
      <p className="text-[13px] leading-[22px] text-text-2">{T.editBody}</p>
      {!moneyOpen && <InlineMessage severity="warn">{lock}</InlineMessage>}
      {waiting && <InlineMessage severity="warn">{D.editWaitingNote}</InlineMessage>}
    </section>
  )
}

/** The order can't be edited now (a VOIDED order): the way back to it. */
export function EditBlocked({ orderId, reason, mobile }: { orderId: number; reason: string; mobile: boolean }) {
  return (
    <section role="alert" className={cn(cardClass, "flex flex-col gap-3", mobile ? "p-3.5" : "px-6 py-5")}>
      <h2 className="flex items-center gap-2 text-[15px] font-bold text-heading">
        <TriangleAlert className="size-5 text-loss" aria-hidden />
        {T.editBlockedTitle}
      </h2>
      <Alert tone="err">{reason}</Alert>
      <div>
        <Link href={`/orders/view/?id=${orderId}`} className={btnClass("outline", mobile ? "lg" : "md")}>
          {T.editBackToOrder}
        </Link>
      </div>
    </section>
  )
}
