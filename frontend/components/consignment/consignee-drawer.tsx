"use client"

// writes: opened only from components/consignment/consignee-page.tsx, components/consignment/consignees-page.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { nameDuplicateMessage } from "@/components/common/copy"
import { DrawerShell, FieldError, SaveError, Switch, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Help, Label } from "@/components/record-sale/primitives"
import { ApiError, createConsignee, updateConsignee, type Consignee, type ConsigneeDetail, type ConsigneeUpdate } from "@/lib/api"
import { bpsToPercentText, percentTextToBps } from "@/lib/consignment"
import { duplicateEntity, isNameDuplicate } from "@/lib/error-codes"
import { toPersianDigits } from "@/lib/persian-numbers"
import { cn } from "@/lib/utils"
import { codeOf } from "./bits"
import { C } from "./copy"

type Draft = { name: string; discount: string; phone: string; notes: string; active: boolean }

const toDraft = (c: Consignee | null): Draft => ({
  name: c?.name ?? "",
  discount: toPersianDigits(bpsToPercentText(c?.default_discount_bps ?? 0)),
  phone: c?.phone ?? "",
  notes: c?.notes ?? "",
  active: c ? c.is_active === 1 : true,
})

/** Trimmed; empty → null (the column is nullable). */
const clean = (v: string): string | null => v.trim() || null

/**
 * «امانت‌دار جدید» / «ویرایش امانت‌دار»: name (required, unique), default discount in percent (0–100, two decimals at
 * most; sent as basis points), phone, note, and (edit only) active. Edit sends only what changed. Re-mount per opening.
 */
export function ConsigneeDrawer({
  open,
  consignee,
  mobile,
  onClose,
  onSaved,
  onGone,
}: {
  open: boolean
  /** null = a new consignee. */
  consignee: Consignee | null
  mobile: boolean
  onClose: () => void
  onSaved: (c: ConsigneeDetail, created: boolean) => void
  /** The consignee no longer exists (404): refresh the list. */
  onGone: () => void
}) {
  const [draft, setDraft] = React.useState<Draft>(() => toDraft(consignee))
  const [busy, setBusy] = React.useState(false)
  const [nameError, setNameError] = React.useState<string | null>(null)
  const [discountError, setDiscountError] = React.useState<string | null>(null)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)
  const set = (k: "name" | "discount" | "phone" | "notes") => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    setDraft((d) => ({ ...d, [k]: e.target.value }))
    if (k === "name") setNameError(null)
    if (k === "discount") setDiscountError(null)
  }

  const submit = async () => {
    setError(null)
    const name = draft.name.trim()
    const bps = percentTextToBps(draft.discount)
    let bad = false
    if (!name) {
      setNameError(C.nameRequired)
      bad = true
    }
    if (bps === null) {
      setDiscountError(C.discountInvalid)
      bad = true
    }
    if (bad || bps === null || busy) return
    const body: ConsigneeUpdate = {}
    if (consignee) {
      if (name !== consignee.name) body.name = name
      if (bps !== consignee.default_discount_bps) body.default_discount_bps = bps
      if (clean(draft.phone) !== consignee.phone) body.phone = clean(draft.phone)
      if (clean(draft.notes) !== consignee.notes) body.notes = clean(draft.notes)
      if (draft.active !== (consignee.is_active === 1)) body.is_active = draft.active ? 1 : 0
      if (Object.keys(body).length === 0) {
        onClose()
        return
      }
    }
    setBusy(true)
    try {
      const saved = consignee
        ? await updateConsignee(consignee.id, body)
        : await createConsignee({ name, default_discount_bps: bps, phone: clean(draft.phone), notes: clean(draft.notes) })
      onSaved(saved, consignee == null)
    } catch (e) {
      if (e instanceof ApiError && isNameDuplicate(e)) setNameError(nameDuplicateMessage(duplicateEntity(e)))
      else if (e instanceof ApiError && e.status === 422 && e.field === "name") setNameError(e.message)
      else {
        setError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "CONSIGNEES") } : { message: String(e), code: "UNKNOWN" })
        if (e instanceof ApiError && e.status === 404) onGone()
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && onClose()}
      mobile={mobile}
      title={consignee ? C.drawerEdit : C.drawerNew}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "grow" : undefined} disabled={busy} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {C.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={onClose}>
            {C.cancel}
          </Btn>
        </>
      }
    >
      <form
        className="flex flex-col gap-3.5"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        {error && <SaveError {...error} />}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cg-name">{C.fieldName}</Label>
          <input
            id="cg-name"
            value={draft.name}
            onChange={set("name")}
            autoComplete="off"
            aria-invalid={!!nameError || undefined}
            className={textInputClass(mobile, !!nameError)}
          />
          {nameError && <FieldError>{nameError}</FieldError>}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cg-discount">{C.fieldDiscount}</Label>
          <input
            id="cg-discount"
            inputMode="decimal"
            dir="ltr"
            value={draft.discount}
            onChange={set("discount")}
            autoComplete="off"
            aria-invalid={!!discountError || undefined}
            className={cn(textInputClass(mobile, !!discountError), "text-right tabular-nums")}
          />
          {discountError ? <FieldError>{discountError}</FieldError> : <Help>{C.discountHelp}</Help>}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cg-phone" optional>
            {C.fieldPhone}
          </Label>
          <input id="cg-phone" type="tel" dir="ltr" value={draft.phone} onChange={set("phone")} autoComplete="off" className={cn(textInputClass(mobile), "text-right tabular-nums")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cg-notes" optional>
            {C.fieldNotes}
          </Label>
          <textarea
            id="cg-notes"
            value={draft.notes}
            onChange={set("notes")}
            className="h-20 w-full resize-none rounded-lg border border-border-strong bg-card px-3 py-2.5 text-sm outline-none placeholder:text-text-3 focus:border-heading focus:ring-3 focus:ring-ring/30"
          />
        </div>
        {consignee && (
          <div className="flex items-start justify-between gap-3 rounded-[10px] bg-surface-2 px-4 py-3">
            <div className="flex min-w-0 flex-col gap-1">
              <span id="cg-active-label" className="text-[13px] font-semibold">
                {C.fieldActive}
              </span>
              <Help>{C.activeHelp}</Help>
            </div>
            <Switch checked={draft.active} onChange={(v) => setDraft((d) => ({ ...d, active: v }))} labelledBy="cg-active-label" />
          </div>
        )}
        {/* Enter in a field submits. */}
        <button type="submit" hidden />
      </form>
    </DrawerShell>
  )
}
