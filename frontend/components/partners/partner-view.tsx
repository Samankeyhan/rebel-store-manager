"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { ArrowRight, HandCoins, Pencil, UserCheck, UserMinus, Users } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { Money } from "@/components/common/money"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { Toast } from "@/components/common/toast"
import { Btn, Help, cardClass } from "@/components/record-sale/primitives"
import {
  ApiError,
  deactivatePartner,
  getPartnerLedger,
  getProfitToComeShares,
  listPartners,
  listShareSets,
  reactivatePartner,
  type Partner,
  type PartnerDetail,
  type ProfitToComeShares,
  type ShareSets,
} from "@/lib/api"
import { bpText, settlementOf } from "@/lib/partners"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { Figures } from "./balances-tab"
import { S } from "./copy"
import { MovementDialog, type MovementMode } from "./movement-dialog"
import { MovementsList } from "./movements-list"
import { PartnerDialog } from "./partner-dialog"
import { ProfitToComeLine } from "./profit-to-come-line"
import { Balance, ConfirmDialog, errorText, monthName } from "./shared"
import { WriteOnly } from "@/components/common/write-only"

type Data =
  | { status: "loading" }
  | { status: "error" }
  | { status: "missing" }
  | { status: "ready"; partner: PartnerDetail; contact: Partner | null; shares: ShareSets; toCome: ProfitToComeShares | null }

/** One partner: balance, month by month, withdrawals and deposits, share history, «تسویه» and deactivation. */
export function PartnerView() {
  useCurrency()
  const mobile = useIsMobile()
  const id = Number(useSearchParams().get("id"))

  const [data, setData] = React.useState<Data>({ status: "loading" })
  const [reloadKey, setReloadKey] = React.useState(0)
  const [movement, setMovement] = React.useState<MovementMode | null>(null)
  const [confirm, setConfirm] = React.useState<"deactivate" | "reactivate" | null>(null)
  const [editing, setEditing] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    let cancelled = false
    // The profit-to-come line is information: when it fails to load the page shows without it.
    Promise.all([getPartnerLedger(id), listShareSets(), getProfitToComeShares().catch(() => null), listPartners()]).then(
      ([partner, shares, toCome, all]) =>
        !cancelled && setData({ status: "ready", partner, contact: all.find((p) => p.id === id) ?? null, shares, toCome }),
      (e: unknown) => !cancelled && setData({ status: e instanceof ApiError && e.status === 404 ? "missing" : "error" })
    )
    return () => {
      cancelled = true
    }
  }, [id, reloadKey])
  const reload = () => {
    if (data.status === "error") setData({ status: "loading" })
    setReloadKey((k) => k + 1)
  }
  const done = (text: string) => {
    setToast(text)
    reload()
  }

  const back = (
    <Link href="/partners/" className="inline-flex items-center gap-1.5 self-start text-[13px] font-semibold text-primary">
      <ArrowRight className="size-4" aria-hidden />
      {S.back}
    </Link>
  )

  if (data.status !== "ready")
    return (
      <div className="flex flex-col gap-3">
        {back}
        {data.status === "loading" ? (
          <LoadingBlock mobile={mobile} label={S.loadingAria} />
        ) : data.status === "missing" ? (
          <StateShell icon={Users} mobile={mobile} title={S.notFound} />
        ) : (
          <ErrorBlock title={S.errorTitle} body={S.errorBody} retry={S.retry} onRetry={reload} mobile={mobile} />
        )}
      </div>
    )

  const { partner, contact, shares, toCome } = data
  const settlement = partner.leaving ? settlementOf(partner.balance) : null
  const gap = settlement ? toCome?.partners.find((p) => p.partner_id === partner.partner_id) : undefined
  const size = mobile ? "lg" : "md"
  const months = [...partner.months].reverse()

  const toggleActive = async (action: "deactivate" | "reactivate") => {
    setBusy(true)
    setError(null)
    try {
      await (action === "deactivate" ? deactivatePartner : reactivatePartner)(partner.partner_id)
      setConfirm(null)
      done(action === "deactivate" ? S.toastDeactivated : S.toastReactivated)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={cn("flex flex-col", mobile ? "gap-3" : "gap-5")}>
      {back}
      <section className={cn(cardClass, "flex flex-col gap-3 px-4 py-3.5")}>
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <h2 dir="auto" className="text-lg font-bold text-heading">
              <ItemName>{partner.name}</ItemName>
            </h2>
            <span className="text-xs text-text-3">
              {partner.is_active !== 1 ? S.inactive : partner.share_bp > 0 ? S.shareNow(partner.share_bp) : S.noShareNow}
            </span>
          </div>
          <Balance value={partner.balance} className="shrink-0 text-lg" />
        </div>
        {(contact?.phone || contact?.notes) && (
          <div className="flex flex-col gap-0.5 text-[13px] text-text-2">
            {contact.phone && (
              <span dir="ltr" className="text-right tabular-nums">
                {contact.phone}
              </span>
            )}
            {contact.notes && (
              <span dir="auto">
                <ItemName>{contact.notes}</ItemName>
              </span>
            )}
          </div>
        )}
        <Figures figures={partner} />
      </section>

      <WriteOnly>
        <div className={cn("flex gap-2", mobile ? "flex-col" : "flex-wrap items-center")}>
          {settlement && (
            <Btn
              variant="primary"
              size={size}
              onClick={() =>
                setMovement({ kind: "new", partnerId: partner.partner_id, movement: settlement.kind, amount: settlement.amount })
              }
            >
              <HandCoins className="size-4" aria-hidden />
              {S.settle}
            </Btn>
          )}
          <Btn size={size} onClick={() => setMovement({ kind: "new", partnerId: partner.partner_id })}>
            {S.recordMovement}
          </Btn>
          {contact && (
            <Btn size={size} onClick={() => setEditing(true)}>
              <Pencil className="size-4" aria-hidden />
              {S.editPartner}
            </Btn>
          )}
          <Btn
            size={size}
            onClick={() => {
              setError(null)
              setConfirm(partner.is_active === 1 ? "deactivate" : "reactivate")
            }}
          >
            {partner.is_active === 1 ? <UserMinus className="size-4" aria-hidden /> : <UserCheck className="size-4" aria-hidden />}
            {partner.is_active === 1 ? S.deactivate : S.reactivate}
          </Btn>
        </div>
      </WriteOnly>
      {settlement && (
        <WriteOnly>
          <Help>{S.settleHelp}</Help>
        </WriteOnly>
      )}
      {gap && gap.last_amount > 0 && <ProfitToComeLine amount={gap.last_amount} becomes="current" />}

      {months.length > 0 && (
        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-bold text-heading">{S.monthsTitle}</h3>
          {mobile ? (
            <ul className="flex flex-col gap-2">
              {months.map((m) => (
                <li key={m.start_date} className={cn(cardClass, "grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 px-3.5 py-3 text-[13px]")}>
                  <b>{monthName(m)}</b>
                  <span className="text-end text-text-3">{S.percent(bpText(m.share_bp))}</span>
                  <span className="text-text-3">{S.colEarned}</span>
                  <Money value={m.earned} className="text-end" />
                  <span className="text-text-3">{S.colAccrual}</span>
                  <Money value={m.earned_accrual} className="text-end text-text-3" />
                  <span className="text-text-3">{S.withdrawn}</span>
                  <Money value={m.withdrawn} className="text-end" />
                  <span className="text-text-3">{S.deposited}</span>
                  <Money value={m.deposited} className="text-end" />
                  <span className="text-text-3">{S.colRunning}</span>
                  <Money value={m.balance} className="text-end font-bold" />
                </li>
              ))}
            </ul>
          ) : (
            <div className={cn(cardClass, "overflow-x-auto")}>
              <table className="w-full border-separate border-spacing-0 text-[13px]">
                <thead>
                  <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-3 [&>th]:text-start [&>th]:whitespace-nowrap">
                    <th scope="col">{S.colMonth}</th>
                    <th scope="col">{S.colShare}</th>
                    <th scope="col">{S.colEarned}</th>
                    <th scope="col">{S.colAccrual}</th>
                    <th scope="col">{S.withdrawn}</th>
                    <th scope="col">{S.deposited}</th>
                    <th scope="col">{S.colRunning}</th>
                  </tr>
                </thead>
                <tbody>
                  {months.map((m) => (
                    <tr key={m.start_date} className="[&>td]:h-11 [&>td]:border-b [&>td]:border-border [&>td]:px-3 [&>td]:whitespace-nowrap">
                      <td className="font-semibold">{monthName(m)}</td>
                      <td className="tabular-nums">{S.percent(bpText(m.share_bp))}</td>
                      <td>
                        <Money value={m.earned} />
                      </td>
                      <td className="text-text-3">
                        <Money value={m.earned_accrual} />
                      </td>
                      <td>
                        <Money value={m.withdrawn} />
                      </td>
                      <td>
                        <Money value={m.deposited} />
                      </td>
                      <td>
                        <Money value={m.balance} className={cn("font-bold", m.balance < 0 && "text-loss")} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <section className="flex flex-col gap-2">
        <h3 className="text-sm font-bold text-heading">{S.movementsTitle}</h3>
        <MovementsList
          rows={partner.movements}
          showPartner={false}
          mobile={mobile}
          onEdit={(row) => setMovement({ kind: "edit", row })}
          onDeleted={() => done(S.toastDeleted)}
        />
      </section>

      {shares.sets.length > 0 && (
        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-bold text-heading">{S.historyTitle}</h3>
          <ul className={cn(cardClass, "flex flex-col px-4 py-1 text-[13px]")}>
            {[...shares.sets].reverse().map((s) => (
              <li key={s.id} className="flex justify-between gap-3 border-b border-border py-2 last:border-b-0">
                <span>{S.historyFrom(monthName(s))}</span>
                <b className="tabular-nums">
                  {S.percent(bpText(s.lines.find((l) => l.partner_id === partner.partner_id)?.basis_points ?? 0))}
                </b>
              </li>
            ))}
          </ul>
        </section>
      )}

      <MovementDialog
        mode={movement}
        partners={[partner]}
        today={partner.today}
        mobile={mobile}
        onClose={() => setMovement(null)}
        onSaved={() => {
          setMovement(null)
          done(S.toastSaved)
        }}
      />
      <ConfirmDialog
        open={confirm !== null}
        title={confirm === "reactivate" ? S.reactivateTitle(partner.name) : S.deactivateTitle(partner.name)}
        confirmLabel={confirm === "reactivate" ? S.confirmReactivate : S.confirmDeactivate}
        busy={busy}
        error={error}
        onConfirm={() => confirm && void toggleActive(confirm)}
        onClose={() => setConfirm(null)}
      >
        <p>{confirm === "reactivate" ? S.reactivateBody : S.deactivateBody}</p>
      </ConfirmDialog>
      {contact && (
        <PartnerDialog
          key={editing ? "open" : "closed"}
          open={editing}
          partner={contact}
          mobile={mobile}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            done(S.toastUpdated)
          }}
        />
      )}
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={S.close} />}
    </div>
  )
}
