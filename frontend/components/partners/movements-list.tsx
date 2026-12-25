"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { HandCoins, Pencil, Trash2 } from "lucide-react"
import { ConfirmDeleteDialog } from "@/components/common/confirm-delete-dialog"
import { Money } from "@/components/common/money"
import { StateShell } from "@/components/common/screen-states"
import { Btn, cardClass } from "@/components/record-sale/primitives"
import { deletePartnerMovement, type PartnerMovement } from "@/lib/api"
import { formatJalali } from "@/lib/jalali"
import { cn } from "@/lib/utils"
import { S } from "./copy"
import { errorText } from "./shared"
import { WriteOnly } from "@/components/common/write-only"

const kindText = (r: PartnerMovement) => (r.kind === "WITHDRAWAL" ? S.withdrawal : S.deposit)
const day = (r: PartnerMovement) => formatJalali(r.day, "yyyy/MM/dd")

/** Withdrawals and deposits, newest first. Rows converted from an old payout are read-only. */
export function MovementsList({
  rows,
  showPartner,
  mobile,
  onEdit,
  onDeleted,
}: {
  rows: PartnerMovement[]
  showPartner: boolean
  mobile: boolean
  onEdit: (row: PartnerMovement) => void
  onDeleted: () => void
}) {
  const [deleting, setDeleting] = React.useState<PartnerMovement | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  if (rows.length === 0)
    return <StateShell icon={HandCoins} mobile={mobile} title={S.noMovementsTitle} body={S.noMovementsBody} />

  const remove = async () => {
    if (!deleting) return
    setBusy(true)
    setError(null)
    try {
      await deletePartnerMovement(deleting.id)
      setDeleting(null)
      onDeleted()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const actions = (r: PartnerMovement) =>
    r.from_payout ? (
      <span className="text-xs text-text-3">{S.fromPayout}</span>
    ) : (
      <WriteOnly>
        <span className="flex gap-1">
          <Btn variant="ghost" size="sm" onClick={() => onEdit(r)}>
            <Pencil className="size-3.5" aria-hidden />
            {S.edit}
          </Btn>
          <Btn
            variant="ghost"
            size="sm"
            onClick={() => {
              setError(null)
              setDeleting(r)
            }}
          >
            <Trash2 className="size-3.5" aria-hidden />
            {S.remove}
          </Btn>
        </span>
      </WriteOnly>
    )

  const kind = (r: PartnerMovement) => (
    <span
      className={cn(
        "rounded-md px-1.5 py-0.5 text-[11px] font-semibold",
        r.kind === "DEPOSIT" ? "bg-profit-soft text-profit" : "bg-surface-2 text-text-2"
      )}
    >
      {kindText(r)}
    </span>
  )

  return (
    <>
      {mobile ? (
        <ul className="flex flex-col gap-2">
          {rows.map((r) => (
            <li key={r.id} className={cn(cardClass, "flex flex-col gap-2 px-3.5 py-3 text-[13px]")}>
              <span className="flex items-center justify-between gap-2">
                <span className="flex min-w-0 items-center gap-2">
                  {kind(r)}
                  {showPartner && (
                    <b dir="auto" className="min-w-0">
                      <ItemName>{r.partner_name}</ItemName>
                    </b>
                  )}
                </span>
                <Money value={r.amount} className="font-bold" />
              </span>
              <span className="tabular-nums text-text-3">{day(r)}</span>
              {r.note && (
                <p dir="auto" className="text-xs text-text-2">
                  <ItemName>{r.note}</ItemName>
                </p>
              )}
              {actions(r)}
            </li>
          ))}
        </ul>
      ) : (
        <section className={cn(cardClass, "overflow-x-auto")}>
          <table className="w-full border-separate border-spacing-0 text-[13.5px]">
            <thead>
              <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-4 [&>th]:text-start [&>th]:whitespace-nowrap">
                <th scope="col">{S.colDate}</th>
                {showPartner && <th scope="col">{S.colPartner}</th>}
                <th scope="col">{S.colKind}</th>
                <th scope="col">{S.colAmount}</th>
                <th scope="col" className="w-full">
                  {S.note}
                </th>
                <th scope="col">
                  <span className="sr-only">{S.colActions}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="[&>td]:h-[48px] [&>td]:border-b [&>td]:border-border [&>td]:px-4 [&>td]:whitespace-nowrap">
                  <td className="tabular-nums">{day(r)}</td>
                  {showPartner && (
                    <td dir="auto" className="font-semibold">
                      <ItemName truncate className="max-w-[180px]">{r.partner_name}</ItemName>
                    </td>
                  )}
                  <td>{kind(r)}</td>
                  <td>
                    <Money value={r.amount} className="font-bold" />
                  </td>
                  <td dir="auto" className={cn(!r.note && "text-text-3")}>
                    <ItemName truncate>{r.note || S.nil}</ItemName>
                  </td>
                  <td>{actions(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <ConfirmDeleteDialog
        open={deleting != null}
        title={deleting ? S.deleteTitle(kindText(deleting)) : ""}
        lines={
          deleting
            ? [
                <b key="who" dir="auto">
                  <ItemName>{deleting.partner_name}</ItemName>
                </b>,
                <span key="what">
                  <Money value={deleting.amount} className="font-bold" /> · {day(deleting)}
                </span>,
              ]
            : []
        }
        confirmLabel={S.confirmDelete}
        busy={busy}
        error={error}
        onConfirm={() => void remove()}
        onClose={() => setDeleting(null)}
      />
    </>
  )
}
