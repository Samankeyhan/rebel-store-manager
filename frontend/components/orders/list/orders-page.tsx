"use client"

import * as React from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { Segment } from "@/components/common/segment"
import { Q } from "@/components/sazito/copy"
import { SazitoQueue } from "@/components/sazito/queue"
import { useIsMobile } from "@/hooks/use-mobile"
import { getNavCounts, getServerNavCounts, subscribeNavCounts } from "@/lib/nav-counts"
import { OrdersList } from "./orders-list"

/**
 * «سفارش‌ها»: the orders, and beside them «از سازیتو», the web shop's orders that wait for a decision. Two separate lists: what
 * waits is in no filter, count or total of the first tab. The tab is `?tab=sazito`; without it the page is the orders list, whose
 * own filters fill the rest of the address.
 */
export function OrdersPage() {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const mobile = useIsMobile()
  const counts = React.useSyncExternalStore(subscribeNavCounts, getNavCounts, getServerNavCounts)
  const tab = params.get("tab") === "sazito" ? "sazito" : "orders"
  const tabs = [
    ["orders", Q.tabOrders],
    ["sazito", Q.tabSazito(counts.sazito ?? 0)],
  ] as const
  return (
    <div className="flex flex-col gap-4">
      <Segment
        value={tab}
        options={tabs}
        onChange={(next) => router.replace(next === "sazito" ? `${pathname}?tab=sazito` : pathname, { scroll: false })}
        label={Q.tabsAria}
        mobile={mobile}
        className="w-full sm:w-fit"
      />
      {tab === "sazito" ? <SazitoQueue /> : <OrdersList />}
    </div>
  )
}
