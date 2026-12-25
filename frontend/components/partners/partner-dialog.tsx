"use client"

// writes: opened only from components/partners/partner-view.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { nameDuplicateMessage } from "@/components/common/copy"
import { DrawerShell, FieldError, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Label } from "@/components/record-sale/primitives"
import { ApiError, updatePartner, type Partner, type PartnerUpdate } from "@/lib/api"
import { duplicateEntity, isNameDuplicate } from "@/lib/error-codes"
import { cn } from "@/lib/utils"
import { S } from "./copy"

/** Trimmed; empty → null (the column is nullable). */
const clean = (v: string): string | null => v.trim() || null

/** A partner's name, phone and notes. Sends only the fields that changed. Re-mount it (key) per opening. */
export function PartnerDialog({
  open,
  partner,
  mobile,
  onClose,
  onSaved,
}: {
  open: boolean
  partner: Partner
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [name, setName] = React.useState(partner.name)
  const [phone, setPhone] = React.useState(partner.phone ?? "")
  const [notes, setNotes] = React.useState(partner.notes ?? "")
  const [busy, setBusy] = React.useState(false)
  const [nameError, setNameError] = React.useState<string | null>(null)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)

  const submit = async () => {
    setError(null)
    if (!name.trim()) {
      setNameError(S.nameRequired)
      return
    }
    if (busy) return
    const body: PartnerUpdate = {}
    if (name.trim() !== partner.name) body.name = name.trim()
    if (clean(phone) !== partner.phone) body.phone = clean(phone)
    if (clean(notes) !== partner.notes) body.notes = clean(notes)
    if (Object.keys(body).length === 0) {
      onClose()
      return
    }
    setBusy(true)
    try {
      await updatePartner(partner.id, body)
      onSaved()
    } catch (e) {
      if (e instanceof ApiError && isNameDuplicate(e)) setNameError(nameDuplicateMessage(duplicateEntity(e)))
      else if (e instanceof ApiError && e.status === 422 && e.field === "name") setNameError(e.message)
      else
        setError(
          e instanceof ApiError
            ? { message: e.message, code: e.status === 0 ? "NET_TIMEOUT" : (e.code ?? `PARTNERS_${e.status}`) }
            : { message: String(e), code: "UNKNOWN" }
        )
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && onClose()}
      mobile={mobile}
      title={S.editTitle}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {S.save}
          </Btn>
          <Btn disabled={busy} onClick={onClose}>
            {S.cancel}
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
          <Label htmlFor="pt-name">{S.fieldName}</Label>
          <input
            id="pt-name"
            value={name}
            onChange={(e) => {
              setName(e.target.value)
              setNameError(null)
            }}
            autoComplete="off"
            aria-invalid={!!nameError || undefined}
            className={textInputClass(mobile, !!nameError)}
          />
          {nameError && <FieldError>{nameError}</FieldError>}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="pt-phone" optional>
            {S.fieldPhone}
          </Label>
          <input
            id="pt-phone"
            type="tel"
            dir="ltr"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            autoComplete="off"
            className={cn(textInputClass(mobile, false), "text-right tabular-nums")}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="pt-notes" optional>
            {S.fieldNotes}
          </Label>
          <textarea
            id="pt-notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="h-20 w-full resize-none rounded-lg border border-border-strong bg-card px-3 py-2.5 text-sm outline-none focus:border-heading focus:ring-3 focus:ring-ring/30"
          />
        </div>
        {/* Enter in a field submits. */}
        <button type="submit" hidden />
      </form>
    </DrawerShell>
  )
}
