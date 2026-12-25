"use client"

import * as React from "react"
import Link from "next/link"
import { Hourglass, PackageCheck } from "lucide-react"
import { cardClass } from "@/components/record-sale/primitives"
import { getAwaiting, type AwaitingOrder, type FulfilResult, type OrderDetail } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { cn } from "@/lib/utils"
import { A } from "./copy"
import { FulfilDialog } from "./fulfil-dialog"
import { WriteBtn } from "@/components/common/write-only"

/**
 * The order page's banner for an order waiting for materials (accounting-rules section 25): what waiting means, what it
 * is short of now (the same oldest-first reading the waiting page gives), and «ساخت و ارسال».
 */
export function AwaitingBanner({
  detail,
  timeZone,
  today,
  mobile,
  onFulfilled,
}: {
  detail: OrderDetail
  timeZone: string
  today: string
  mobile: boolean
  onFulfilled: (result: FulfilResult) => void
}) {
  const { order } = detail
  const [row, setRow] = React.useState<AwaitingOrder | null>(null)
  const [open, setOpen] = React.useState(false)

  React.useEffect(() => {
    let cancelled = false
    getAwaiting().then(
      (list) => !cancelled && setRow(list.orders.find((o) => o.id === order.id) ?? null),
      () => undefined // the banner still works without the shortage list; the dialog asks the server
    )
    return () => {
      cancelled = true
    }
  }, [order.id])

  return (
    <section role="status" className={cn(cardClass, "flex flex-col gap-2.5 border-warn bg-warn-soft", mobile ? "p-3.5" : "px-5 py-4")}>
      <div className="flex items-center gap-2 text-[14px] font-bold text-heading">
        <Hourglass className="size-4 text-warn" aria-hidden />
        {A.bannerTitle}
      </div>
      <p className="text-[13px] leading-[22px] text-text-2">{A.bannerBody}</p>
      <p className="text-xs text-text-3 tabular-nums">{A.bannerMade(order.sale_moment ? formatDay(order.sale_moment, timeZone) : "")}</p>
      {row && row.problem == null && row.shortages_alone.length === 0 && row.fifo_fulfillable === 1 && (
        <p className="text-[13px] font-medium text-profit">{A.bannerFits}</p>
      )}
      {row && row.shortages_alone.length > 0 && (
        <div className="flex flex-col gap-0.5 text-[13px]">
          <span className="font-medium">{A.bannerShort}</span>
          <ul className="ps-1 tabular-nums">
            {row.shortages_alone.map((s) => (
              <li key={`${s.item_type}:${s.item_id}`}>{A.missingRow(s.item_name, s.missing, s.unit)}</li>
            ))}
          </ul>
        </div>
      )}
      {row?.problem === "PRODUCT_NO_UNIT_COST" && <p className="text-[13px] text-loss">{A.problemNoCost}</p>}
      {row?.problem === "PRODUCT_NO_RECIPE" && <p className="text-[13px] text-loss">{A.problemNoRecipe}</p>}
      <div className={cn("flex gap-2", mobile ? "flex-col" : "flex-wrap items-center")}>
        <WriteBtn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "w-full" : undefined} onClick={() => setOpen(true)}>
          <PackageCheck className="size-4" />
          {A.fulfil}
        </WriteBtn>
        <Link href="/orders/awaiting/" className="text-[13px] font-medium text-heading underline">
          {A.openList}
        </Link>
      </div>
      <FulfilDialog
        open={open}
        onOpenChange={setOpen}
        orders={[{ id: order.id, invoice_number: order.invoice_number }]}
        today={today}
        mobile={mobile}
        onDone={(result) => {
          setOpen(false)
          onFulfilled(result)
        }}
      />
    </section>
  )
}

/** "2026-12-01 08:00:00" (UTC moment) as the store-local Gregorian day the Jalali formatter takes. */
function formatDay(moment: string, timeZone: string): string {
  return formatJalaliDateTime(moment, timeZone)
}
