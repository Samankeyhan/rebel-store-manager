"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { Handshake, Pencil, Plus, Search, SearchX } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Money } from "@/components/common/money"
import { Toast } from "@/components/common/toast"
import { norm } from "@/components/products/figures"
import { Btn, btnClass, cardClass } from "@/components/record-sale/primitives"
import { listConsignees, type Consignee } from "@/lib/api"
import { bpsToPercentText } from "@/lib/consignment"
import { formatNumber, toPersianDigits } from "@/lib/persian-numbers"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { ConsigneeDrawer } from "./consignee-drawer"
import { C } from "./copy"
import { WriteBtn, WriteOnly } from "@/components/common/write-only"

type List = { status: "loading" } | { status: "error" } | { status: "ready"; consignees: Consignee[] }
type DrawerState = { open: boolean; consignee: Consignee | null; key: number }

const byName = (a: Consignee, b: Consignee) => a.name.localeCompare(b.name, "fa")
export const consigneeHref = (id: number) => `/consignment/view/?id=${id}`

/**
 * «امانی»: the consignees («امانت‌داران») with the goods each holds (units, value at cost and at price) and what each owes
 * («بدهی امانی»), every figure from the API. Desktop: table; mobile: cards and a sticky add button. Add/edit in a drawer
 * (a bottom sheet on mobile). A row opens the consignee's page.
 */
export function ConsigneesPage() {
  useCurrency()
  const mobile = useIsMobile()
  const router = useRouter()
  const [showInactive, setShowInactive] = React.useState(false)
  const [list, setList] = React.useState<List>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  const [search, setSearch] = React.useState("")
  const [drawer, setDrawer] = React.useState<DrawerState>({ open: false, consignee: null, key: 0 })
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    let cancelled = false
    listConsignees(showInactive).then(
      (consignees) => !cancelled && setList({ status: "ready", consignees: [...consignees].sort(byName) }),
      () => !cancelled && setList({ status: "error" })
    )
    return () => {
      cancelled = true
    }
  }, [attempt, showInactive])
  const reload = () => {
    setList({ status: "loading" })
    setAttempt((a) => a + 1)
  }

  const openDrawer = (consignee: Consignee | null) => setDrawer((d) => ({ open: true, consignee, key: d.key + 1 }))
  const closeDrawer = () => setDrawer((d) => ({ ...d, open: false }))

  const q = norm(search)
  const consignees = list.status === "ready" ? list.consignees : []
  const rows = q ? consignees.filter((c) => [c.name, c.phone, c.notes].some((v) => v && norm(v).includes(q))) : consignees
  // totals of what is shown on the screen: sums of the API's integers, never recomputed money
  const owedTotal = consignees.reduce((sum, c) => sum + c.owed, 0)
  const outTotal = consignees.reduce((sum, c) => sum + c.units_out, 0)

  const searchBox = (
    <div className={cn("relative flex items-center", mobile ? "w-full" : "w-[280px]")}>
      <Search className="pointer-events-none absolute start-3 size-4 text-text-3" aria-hidden />
      <input
        type="search"
        aria-label={C.searchAria}
        placeholder={C.search}
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className={cn(
          "w-full rounded-lg border border-border-strong bg-card ps-9 pe-3 text-sm outline-none placeholder:text-text-3 focus:border-heading focus:ring-3 focus:ring-ring/30",
          mobile ? "h-11" : "h-10"
        )}
      />
    </div>
  )
  const inactiveToggle = (
    <label className="flex cursor-pointer items-center gap-2 text-[13px] text-text-2">
      <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} className="size-4 cursor-pointer accent-primary" />
      {C.showInactive}
    </label>
  )
  const summary = list.status === "ready" && consignees.length > 0 && (
    <div className={cn(cardClass, "flex flex-wrap gap-x-8 gap-y-1 px-4 py-3 text-[13px]")}>
      <span>
        {C.totalOwed}{" "}
        <b>
          <Money value={owedTotal} />
        </b>
      </span>
      <span>
        {C.totalOut} <b>{C.units(outTotal)}</b>
      </span>
    </div>
  )

  const ownerName = (c: Consignee, truncate?: boolean) => (
    <span className="flex min-w-0 items-center gap-2">
      <ItemName truncate={truncate} className="font-bold">{c.name}</ItemName>
      {c.is_active !== 1 && <span className="shrink-0 rounded-full bg-surface-3 px-2 py-0.5 text-[11px] text-text-3">{C.inactive}</span>}
    </span>
  )

  let body: React.ReactNode
  if (list.status === "error")
    body = <ErrorBlock title={C.errorTitle} body={C.errorBody} retry={C.retryLabel} onRetry={reload} mobile={mobile} />
  else if (list.status === "loading") body = <LoadingBlock mobile={mobile} label={C.loadingAria} />
  else if (consignees.length === 0)
    body = (
      <StateShell
        icon={Handshake}
        mobile={mobile}
        title={C.emptyTitle}
        body={mobile ? C.emptyBodyMobile : C.emptyBody}
        action={
          <WriteBtn variant="primary" size={mobile ? "lg" : "md"} className="mt-1.5" onClick={() => openDrawer(null)}>
            <Plus className="size-4" />
            {C.emptyCta}
          </WriteBtn>
        }
      />
    )
  else if (rows.length === 0)
    body = (
      <StateShell
        icon={SearchX}
        mobile={mobile}
        title={C.noMatch(search.trim())}
        action={
          <Btn size="sm" className="mt-1" onClick={() => setSearch("")}>
            {C.clearSearch}
          </Btn>
        }
      />
    )
  else if (mobile)
    body = (
      <div className="flex flex-col gap-3">
        {rows.map((c) => (
          <div key={c.id} className={cn(cardClass, "flex flex-col gap-2 px-3.5 py-3")}>
            <div className="flex items-center justify-between gap-3">
              <Link href={consigneeHref(c.id)} className="min-w-0 grow text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/30">
                {ownerName(c)}
              </Link>
              <WriteBtn variant="ghost" size="sm" className="size-9 shrink-0 px-0" aria-label={`${C.edit} — ${c.name}`} onClick={() => openDrawer(c)}>
                <Pencil className="size-4" />
              </WriteBtn>
            </div>
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
              <div className="flex flex-col">
                <dt className="text-text-3">{C.colOwed}</dt>
                <dd className={cn("font-bold", c.owed > 0 && "text-loss")}>{c.owed > 0 ? <Money value={c.owed} /> : <span className="text-text-3">{C.noOwed}</span>}</dd>
              </div>
              <div className="flex flex-col">
                <dt className="text-text-3">{C.colUnits}</dt>
                <dd className="font-bold">{C.units(c.units_out)}</dd>
              </div>
              <div className="flex flex-col">
                <dt className="text-text-3">{C.colValuePrice}</dt>
                <dd>
                  <Money value={c.value_out_price} />
                </dd>
              </div>
              <div className="flex flex-col">
                <dt className="text-text-3">{C.colDiscount}</dt>
                <dd className="tabular-nums">{toPersianDigits(bpsToPercentText(c.default_discount_bps))}٪</dd>
              </div>
            </dl>
          </div>
        ))}
      </div>
    )
  else
    body = (
      <section className={cn(cardClass, "overflow-hidden")}>
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-[13.5px]">
            <thead>
              <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:text-start [&>th]:whitespace-nowrap">
                <th scope="col" className="w-full">
                  {C.colName}
                </th>
                <th scope="col">{C.colDiscount}</th>
                <th scope="col" className="text-end!">
                  {C.colUnits}
                </th>
                <th scope="col">{C.colValueCost}</th>
                <th scope="col">{C.colValuePrice}</th>
                <th scope="col">{C.colOwed}</th>
                <th scope="col" className="w-14">
                  <span className="sr-only">{C.edit}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr
                  key={c.id}
                  onClick={() => router.push(consigneeHref(c.id))}
                  className="cursor-pointer hover:[&>td]:bg-surface-2 [&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap"
                >
                  <td className="max-w-[260px]">
                    <Link
                      href={consigneeHref(c.id)}
                      onClick={(e) => e.stopPropagation()}
                      className="outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30"
                    >
                      {ownerName(c, true)}
                    </Link>
                  </td>
                  <td className="tabular-nums text-text-2">{toPersianDigits(bpsToPercentText(c.default_discount_bps))}٪</td>
                  <td className="text-end tabular-nums">{formatNumber(c.units_out)}</td>
                  <td>
                    <Money value={c.value_out_cost} />
                  </td>
                  <td>
                    <Money value={c.value_out_price} />
                  </td>
                  <td className={cn("font-bold", c.owed > 0 && "text-loss")}>{c.owed > 0 ? <Money value={c.owed} /> : <span className="font-normal text-text-3">—</span>}</td>
                  <td>
                    <WriteBtn
                      variant="ghost"
                      size="sm"
                      className="size-8 px-0"
                      aria-label={`${C.edit} — ${c.name}`}
                      onClick={(e) => {
                        e.stopPropagation()
                        openDrawer(c)
                      }}
                    >
                      <Pencil className="size-4" />
                    </WriteBtn>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )

  const drawerNode = (
    <ConsigneeDrawer
      key={drawer.key}
      open={drawer.open}
      consignee={drawer.consignee}
      mobile={mobile}
      onClose={closeDrawer}
      onSaved={(c, created) => {
        closeDrawer()
        reload()
        setToast(created ? C.toastCreated(c.name) : C.toastUpdated(c.name))
      }}
      onGone={reload}
    />
  )
  const toastNode = toast && <Toast title={toast} onClose={closeToast} closeLabel={C.close} />

  if (mobile)
    return (
      <div className="flex flex-col gap-3 pb-40">
        {searchBox}
        {inactiveToggle}
        {summary}
        {body}
        <WriteOnly>
          <div className="fixed inset-x-0 bottom-0 z-30 flex flex-col gap-2 border-t border-border bg-card px-4 pt-3 pb-5">
            <Link href="/consignment/new/" className={btnClass("primary", "lg", "w-full")}>
              <Handshake className="size-[18px]" />
              {C.newHandover}
            </Link>
            <Btn size="lg" className="w-full" onClick={() => openDrawer(null)}>
              <Plus className="size-[18px]" />
              {C.newConsignee}
            </Btn>
          </div>
        </WriteOnly>
        {drawerNode}
        {toastNode}
      </div>
    )

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-5">
          {searchBox}
          {inactiveToggle}
        </div>
        <WriteOnly>
          <div className="flex items-center gap-2">
            <Btn onClick={() => openDrawer(null)}>
              <Plus className="size-4" />
              {C.newConsignee}
            </Btn>
            <Link href="/consignment/new/" className={btnClass("primary")}>
              <Handshake className="size-4" />
              {C.newHandover}
            </Link>
          </div>
        </WriteOnly>
      </div>
      {summary}
      {body}
      {drawerNode}
      {toastNode}
    </div>
  )
}
