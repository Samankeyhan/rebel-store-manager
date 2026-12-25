"use client"

import * as React from "react"
import { Loader2, MoreHorizontal, Pencil, Undo2 } from "lucide-react"
import { DateField } from "@/components/common/date-field"
import { ItemName } from "@/components/common/item-name"
import { Btn, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import { textInputClass } from "@/components/products/drawer-shell"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { ApiError, undoWaste, updateWaste, type Adjustment, type WasteUpdate } from "@/lib/api"
import { dateToISO, utcToLocal } from "@/lib/jalali"
import { formatQuantity, parseDecimal, quantityText } from "@/lib/persian-numbers"
import { cn } from "@/lib/utils"
import { A } from "./copy"
import { useCanWrite } from "@/lib/use-session"

export type WasteAction = { mode: "edit" | "undo"; row: Adjustment }

/** «⋯» of a waste row: edit or undo. */
export function WasteMenu({ row, mobile, onPick }: { row: Adjustment; mobile?: boolean; onPick: (a: WasteAction) => void }) {
  const canWrite = useCanWrite()
  if (!canWrite) return null
  return (
    <DropdownMenu dir="rtl">
      <DropdownMenuTrigger asChild>
        <Btn variant="ghost" size="sm" className={mobile ? "size-11 px-0" : "w-8 px-0"} aria-label={A.rowActions(row.item_name ?? "")}>
          <MoreHorizontal className="size-4" />
        </Btn>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-44">
        <DropdownMenuItem onSelect={() => onPick({ mode: "edit", row })} className={mobile ? "min-h-11" : undefined}>
          <Pencil />
          {A.edit}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => onPick({ mode: "undo", row })} className={mobile ? "min-h-11" : undefined}>
          <Undo2 />
          {A.undo}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/**
 * The edit form or the undo confirmation of one waste entry. Sends only what changed; the server refuses a closed day,
 * a later stocktake, short stock and a future date, and its Persian reason is shown here. Re-mount it (key) per opening.
 */
export function WasteDialog({
  action,
  unit,
  service,
  timeZone,
  mobile,
  onClose,
  onDone,
}: {
  action: WasteAction
  unit: string
  /** A SERVICE has no stock and keeps a price per unit on the entry. */
  service: boolean
  timeZone: string
  mobile?: boolean
  onClose: () => void
  onDone: (message: string) => void
}) {
  const { row, mode } = action
  const name = row.item_name ?? ""
  const before = {
    quantity: -row.quantity_change,
    day: utcToLocal(row.movement_date, timeZone)?.iso ?? row.movement_date.slice(0, 10),
    notes: row.notes ?? "",
    price: row.unit_cost_at_time,
  }
  const [qtyText, setQtyText] = React.useState(() => quantityText(before.quantity))
  const [day, setDay] = React.useState(before.day)
  const [notes, setNotes] = React.useState(before.notes)
  const [price, setPrice] = React.useState<number | null | undefined>(before.price ?? 0)
  const [today] = React.useState(() => dateToISO(new Date()))
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const id = React.useId()

  const quantity = parseDecimal(qtyText)
  const qtyError =
    quantity == null || quantity <= 0
      ? A.qtyRequired
      : row.item_type === "PRODUCT" && !Number.isInteger(quantity)
        ? A.qtyFraction
        : null
  const priceError = service && price !== before.price && !(typeof price === "number" && price > 0) ? A.servicePriceRequired : null

  const save = async () => {
    if (busy || (mode === "edit" && (qtyError || priceError))) return
    const body: WasteUpdate = {}
    if (mode === "edit") {
      if (quantity !== before.quantity) body.quantity = quantity
      if (day !== before.day) body.movement_date = day
      if (notes.trim() !== before.notes) body.notes = notes.trim() || null
      if (service && typeof price === "number" && price !== before.price) body.unit_cost = price
      if (Object.keys(body).length === 0) {
        onClose()
        return
      }
    }
    setBusy(true)
    setError(null)
    try {
      if (mode === "edit") await updateWaste(row.id, body)
      else await undoWaste(row.id)
      onDone(mode === "edit" ? A.toastEdited(name) : A.toastUndone(name))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const title = mode === "edit" ? A.editTitle : A.undoTitle
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent
        showCloseButton={false}
        aria-labelledby={id}
        style={{ maxWidth: "min(440px, calc(100% - 1rem))" }}
        className="max-h-[calc(100%-2rem)] w-full gap-0 overflow-y-auto rounded-[14px] border border-border bg-card p-0 ring-0 sm:max-w-none"
      >
        <div className="border-b border-border px-5 py-4">
          <DialogTitle id={id} className="text-base font-bold text-heading">
            {title}
          </DialogTitle>
          <DialogDescription className="sr-only">{title}</DialogDescription>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <div className="flex flex-col gap-3 px-5 py-4 text-sm">
            <ItemName className="font-bold">{name}</ItemName>
            {error && <InlineMessage severity="error">{error}</InlineMessage>}
            {mode === "undo" ? (
              <>
                <p>{service ? A.undoService : A.undoStock(`${formatQuantity(before.quantity)} ${unit}`)}</p>
                {!service && <p className="text-xs text-text-2">{A.undoCost}</p>}
              </>
            ) : (
              <>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor={`${id}-qty`}>{A.editQty(unit)}</Label>
                  <input
                    id={`${id}-qty`}
                    inputMode="decimal"
                    value={qtyText}
                    onChange={(e) => setQtyText(e.target.value)}
                    aria-invalid={!!qtyError || undefined}
                    className={cn(textInputClass(!!mobile, !!qtyError), "tabular-nums")}
                  />
                  {qtyError && <InlineMessage severity="error">{qtyError}</InlineMessage>}
                </div>
                {service && (
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor={`${id}-price`}>{A.fieldServicePrice}</Label>
                    <MoneyInput id={`${id}-price`} value={price} onValue={(v) => setPrice(v)} />
                    {priceError && <InlineMessage severity="error">{priceError}</InlineMessage>}
                  </div>
                )}
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor={`${id}-day`}>{A.fieldDate}</Label>
                  <DateField id={`${id}-day`} value={day} today={today} onChange={setDay} todayLabel={A.today} mobile={mobile} />
                </div>
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor={`${id}-notes`} optional>
                    {A.fieldReason}
                  </Label>
                  <input
                    id={`${id}-notes`}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    autoComplete="off"
                    className={textInputClass(!!mobile, false)}
                  />
                </div>
                <p className="text-xs text-text-3">{A.editHelp}</p>
              </>
            )}
          </div>
          <div className="flex items-center gap-2 border-t border-border bg-surface-2 px-5 py-3">
            <Btn
              variant="primary"
              disabled={busy || (mode === "edit" && !!(qtyError || priceError))}
              aria-busy={busy || undefined}
              onClick={() => void save()}
            >
              {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
              {mode === "edit" ? A.editSave : A.undoOk}
            </Btn>
            <Btn disabled={busy} onClick={onClose}>
              {A.cancel}
            </Btn>
          </div>
          {/* Enter in a field saves. */}
          {mode === "edit" && <button type="submit" hidden />}
        </form>
      </DialogContent>
    </Dialog>
  )
}
