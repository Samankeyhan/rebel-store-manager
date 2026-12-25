"use client"

import * as React from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { HandCoins, Percent } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { ErrorBlock, LoadingBlock } from "@/components/common/screen-states"
import { Segment } from "@/components/common/segment"
import { Toast } from "@/components/common/toast"
import { textInputClass } from "@/components/products/drawer-shell"
import { Btn } from "@/components/record-sale/primitives"
import {
  deleteShareSet,
  getPartnerBalances,
  listClosings,
  listPartnerMovements,
  listShareSets,
  type Closing,
  type PartnerBalances,
  type PartnerMovement,
  type ShareSets,
} from "@/lib/api"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { BalancesTab } from "./balances-tab"
import { ClosingsTab } from "./closings-tab"
import { S } from "./copy"
import { MovementDialog, type MovementMode } from "./movement-dialog"
import { MovementsList } from "./movements-list"
import { ShareDialog } from "./share-dialog"
import { ShareHistory } from "./share-history"
import { errorText } from "./shared"
import { WriteOnly } from "@/components/common/write-only"

const TABS = ["balances", "movements", "closings"] as const
type Tab = (typeof TABS)[number]
const isTab = (v: string | null): v is Tab => TABS.includes(v as Tab)

type Data =
  | { status: "loading" }
  | { status: "error" }
  | {
      status: "ready"
      balances: PartnerBalances
      movements: PartnerMovement[]
      closings: Closing[]
      shares: ShareSets
    }

/**
 * شرکا: each partner's balance («مانده‌ها»), the withdrawals and deposits
 * (?tab=movements) and the period closings (?tab=closings). Every figure
 * comes from db/; the screens only show and warn.
 */
export function PartnersPage() {
  // Re-render the whole screen when the display currency switches (lib/money.ts).
  useCurrency()
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const mobile = useIsMobile()

  const tabParam = params.get("tab")
  const tab: Tab = isTab(tabParam) ? tabParam : "balances"

  const [data, setData] = React.useState<Data>({ status: "loading" })
  const [reloadKey, setReloadKey] = React.useState(0)
  const [movement, setMovement] = React.useState<MovementMode | null>(null)
  const [sharesOpen, setSharesOpen] = React.useState(false)
  const [filter, setFilter] = React.useState<number | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    let cancelled = false
    Promise.all([getPartnerBalances(), listPartnerMovements(), listClosings(), listShareSets()]).then(
      ([balances, movements, closings, shares]) =>
        !cancelled && setData({ status: "ready", balances, movements, closings, shares }),
      () => !cancelled && setData({ status: "error" })
    )
    return () => {
      cancelled = true
    }
  }, [reloadKey])
  // The current data stays on screen while it refreshes after a save.
  const reload = () => {
    if (data.status === "error") setData({ status: "loading" })
    setReloadKey((k) => k + 1)
  }
  const done = (text: string) => {
    setToast(text)
    reload()
  }

  const setTab = (t: Tab) => {
    const next = new URLSearchParams(window.location.search)
    if (t === "balances") next.delete("tab")
    else next.set("tab", t)
    const qs = next.toString()
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
  }

  const options = [
    ["balances", S.tabBalances],
    ["movements", S.tabMovements],
    ["closings", S.tabClosings],
  ] as const

  const tabs = mobile ? (
    <Segment<Tab> value={tab} options={options} onChange={setTab} label={S.tabsLabel} mobile className="grid grid-cols-3" />
  ) : (
    <div role="tablist" aria-label={S.tabsLabel} className="flex gap-1 border-b border-border">
      {options.map(([id, label]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={tab === id}
          onClick={() => setTab(id)}
          className={cn(
            "-mb-px inline-flex h-10 cursor-pointer items-center border-b-2 border-transparent px-3 text-[13.5px] font-semibold whitespace-nowrap text-text-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/30",
            tab === id && "border-primary text-heading"
          )}
        >
          {label}
        </button>
      ))}
    </div>
  )

  let content: React.ReactNode
  if (data.status === "loading") content = <LoadingBlock mobile={mobile} label={S.loadingAria} />
  else if (data.status === "error")
    content = <ErrorBlock title={S.errorTitle} body={S.errorBody} retry={S.retry} onRetry={reload} mobile={mobile} />
  else {
    const { balances, movements, closings, shares } = data
    const size = mobile ? "lg" : "md"
    const actions = tab !== "closings" && (
      <WriteOnly>
        <div className={cn("flex gap-2", mobile ? "flex-col" : "flex-wrap items-center")}>
          <Btn variant="primary" size={size} disabled={balances.partners.length === 0} onClick={() => setMovement({ kind: "new" })}>
            <HandCoins className="size-4" aria-hidden />
            {S.recordMovement}
          </Btn>
          <Btn size={size} onClick={() => setSharesOpen(true)}>
            <Percent className="size-4" aria-hidden />
            {S.editShares}
          </Btn>
        </div>
      </WriteOnly>
    )
    content = (
      <>
        {actions}
        {tab === "balances" && (
          <>
            <p className="text-[13px] text-text-3">{S.intro}</p>
            <BalancesTab data={balances} mobile={mobile} />
            <ShareHistory
              shares={shares}
              onDelete={async (id) => {
                try {
                  await deleteShareSet(id)
                  done(S.toastDeleted)
                } catch (e) {
                  setToast(errorText(e))
                }
              }}
            />
          </>
        )}
        {tab === "movements" && (
          <>
            <select
              aria-label={S.filterPartner}
              value={filter ?? ""}
              onChange={(e) => setFilter(e.target.value ? Number(e.target.value) : null)}
              className={cn(textInputClass(mobile), !mobile && "max-w-[260px]")}
            >
              <option value="">{S.allPartners}</option>
              {balances.partners.map((p) => (
                <option key={p.partner_id} value={p.partner_id}>
                  {p.name}
                </option>
              ))}
            </select>
            <MovementsList
              rows={filter == null ? movements : movements.filter((r) => r.partner_id === filter)}
              showPartner
              mobile={mobile}
              onEdit={(row) => setMovement({ kind: "edit", row })}
              onDeleted={() => done(S.toastDeleted)}
            />
          </>
        )}
        {tab === "closings" && (
          <ClosingsTab
            rows={closings}
            today={balances.today}
            mobile={mobile}
            onClosed={() => done(S.toastClosed)}
            onReopened={() => done(S.toastReopened)}
          />
        )}
        <MovementDialog
          mode={movement}
          partners={balances.partners}
          today={balances.today}
          mobile={mobile}
          onClose={() => setMovement(null)}
          onSaved={() => {
            setMovement(null)
            done(S.toastSaved)
          }}
        />
        <ShareDialog
          open={sharesOpen}
          shares={shares}
          partners={balances.partners}
          mobile={mobile}
          onClose={() => setSharesOpen(false)}
          onSaved={() => {
            setSharesOpen(false)
            done(S.toastShares)
          }}
        />
      </>
    )
  }

  return (
    <div className={cn("flex flex-col", mobile ? "gap-3" : "gap-5")}>
      {tabs}
      {content}
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={S.close} />}
    </div>
  )
}
