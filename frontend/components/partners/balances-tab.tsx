"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { Users } from "lucide-react"
import { Money } from "@/components/common/money"
import { StateShell } from "@/components/common/screen-states"
import { Switch } from "@/components/products/drawer-shell"
import { Alert, cardClass } from "@/components/record-sale/primitives"
import type { PartnerBalance, PartnerBalances } from "@/lib/api"
import { cn } from "@/lib/utils"
import { S } from "./copy"
import { Balance } from "./shared"

/** The figures of one partner (or of the total): earned, withdrawn, deposited and what is left. */
export function Figures({ figures }: { figures: PartnerBalances["total"] }) {
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 text-[13px]">
      <dt className="whitespace-nowrap text-text-3">{S.earned}</dt>
      <dd className="flex flex-col items-end">
        <Money value={figures.earned} />
        <span className="text-[11px] text-text-3">{S.accrual(figures.earned_accrual)}</span>
      </dd>
      <dt className="whitespace-nowrap text-text-3">{S.withdrawn}</dt>
      <dd className="text-end">
        <Money value={figures.withdrawn} />
      </dd>
      <dt className="whitespace-nowrap text-text-3">{S.deposited}</dt>
      <dd className="text-end">
        <Money value={figures.deposited} />
      </dd>
    </dl>
  )
}

/**
 * «مانده‌ها»: one card per partner and the total. Inactive partners are hidden
 * until the switch shows them; the total always includes them.
 */
export function BalancesTab({ data, mobile }: { data: PartnerBalances; mobile: boolean }) {
  const [showInactive, setShowInactive] = React.useState(false)
  const hasInactive = data.partners.some((p) => p.is_active !== 1)
  const rows = data.partners.filter((p) => showInactive || p.is_active === 1)

  if (data.partners.length === 0) return <StateShell icon={Users} mobile={mobile} title={S.emptyTitle} body={S.emptyBody} />

  const card = (p: PartnerBalance) => (
    <li key={p.partner_id} className={cn(cardClass, "flex flex-col gap-3 px-4 py-3.5", p.is_active !== 1 && "opacity-80")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <Link
            href={`/partners/view/?id=${p.partner_id}`}
            dir="auto"
            className="break-words text-[15px] font-bold text-heading hover:underline"
          >
            <ItemName>{p.name}</ItemName>
          </Link>
          <span className="text-xs text-text-3">
            {p.is_active !== 1 ? S.inactive : p.share_bp > 0 ? S.shareNow(p.share_bp) : S.noShareNow}
          </span>
        </div>
        <Balance value={p.balance} className="ms-auto shrink-0 text-[15px]" />
      </div>
      <Figures figures={p} />
      <Link href={`/partners/view/?id=${p.partner_id}`} className="self-start text-xs font-semibold text-primary hover:underline">
        {S.details}
      </Link>
    </li>
  )

  return (
    <div className="flex flex-col gap-3">
      {!data.has_share_set && (
        <Alert tone="warn" icon="triangle" title={S.noShareSetTitle}>
          {S.noShareSetBody}
        </Alert>
      )}
      <section className={cn(cardClass, "flex flex-col gap-3 px-4 py-3.5")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <b className="text-[14px] text-heading">{S.totalTitle}</b>
          <span className="flex flex-col items-end">
            <Money value={data.available} className="text-[17px] font-bold" />
            <span className="text-[11px] text-text-3">{S.available}</span>
          </span>
        </div>
        <Figures figures={data.total} />
        {data.unallocated !== 0 && <p className="text-xs text-text-3">{S.unallocated(data.unallocated)}</p>}
      </section>
      {hasInactive && (
        <label className="flex items-center gap-2 text-[13px] text-text-2">
          <Switch checked={showInactive} onChange={setShowInactive} labelledBy="pt-show-inactive" />
          <span id="pt-show-inactive">{S.showInactive}</span>
        </label>
      )}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(300px,100%),1fr))] gap-3">{rows.map(card)}</ul>
    </div>
  )
}
