"use client"

// writes: opened only from components/partners/partner-view.tsx, components/partners/partners-page.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { DateField } from "@/components/common/date-field"
import { Money } from "@/components/common/money"
import { Segment } from "@/components/common/segment"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Alert, Btn, Help, InlineMessage, Label, MoneyInput } from "@/components/record-sale/primitives"
import {
  ApiError,
  createPartnerMovement,
  previewPartnerMovement,
  updatePartnerMovement,
  type PartnerBalance,
  type PartnerMovement,
  type PartnerMovementPreview,
  type PartnerMovementUpdate,
} from "@/lib/api"
import { advanceWarning } from "@/lib/partners"
import { S, advanceWarningText } from "./copy"
import { errorText } from "./shared"

type Kind = PartnerMovement["kind"]

/** What the form opens with: a new movement (optionally pre-filled, as «تسویه» does) or one being edited. */
export type MovementMode =
  | { kind: "new"; partnerId?: number; movement?: Kind; amount?: number }
  | { kind: "edit"; row: PartnerMovement }

const PREVIEW_DELAY_MS = 300

/**
 * «برداشت / واریز». The warning about an advance comes from
 * POST /partner-movements/preview and never disables «ذخیره».
 */
export function MovementDialog({
  mode,
  partners,
  today,
  mobile,
  onClose,
  onSaved,
}: {
  mode: MovementMode | null
  partners: PartnerBalance[]
  today: string
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [partnerId, setPartnerId] = React.useState<number | null>(null)
  const [kind, setKind] = React.useState<Kind>("WITHDRAWAL")
  /** Integer Rial; undefined = empty; null = text that gives no exact amount. */
  const [amount, setAmount] = React.useState<number | null | undefined>(undefined)
  const [date, setDate] = React.useState(today)
  const [note, setNote] = React.useState("")
  const [touched, setTouched] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  const [preview, setPreview] = React.useState<{ key: string; data: PartnerMovementPreview } | null>(null)

  // Keep the last mode while the drawer animates closed; reset on open.
  const [shown, setShown] = React.useState<MovementMode | null>(null)
  if (mode !== shown && mode) {
    setShown(mode)
    const row = mode.kind === "edit" ? mode.row : null
    setPartnerId(row ? row.partner_id : mode.kind === "new" ? (mode.partnerId ?? null) : null)
    setKind(row ? row.kind : mode.kind === "new" ? (mode.movement ?? "WITHDRAWAL") : "WITHDRAWAL")
    setAmount(row ? row.amount : mode.kind === "new" ? mode.amount : undefined)
    setDate(row ? row.day : today)
    setNote(row?.note ?? "")
    setTouched(false)
    setSaveError(null)
    setPreview(null)
  }
  const m = mode ?? shown
  const open = mode != null
  const editing = m?.kind === "edit" ? m.row : null

  const ready = partnerId != null && amount != null && amount > 0
  const key = ready ? `${partnerId}|${kind}|${amount}|${editing?.id ?? ""}` : null

  React.useEffect(() => {
    if (!open || !key || partnerId == null || !amount) return
    let cancelled = false
    const t = window.setTimeout(() => {
      previewPartnerMovement({ partner_id: partnerId, kind, amount, exclude_movement_id: editing?.id ?? null }).then(
        (data) => !cancelled && setPreview({ key, data }),
        // The preview only warns; a failure shows nothing and the save reports its own error.
        () => !cancelled && setPreview(null)
      )
    }, PREVIEW_DELAY_MS)
    return () => {
      cancelled = true
      window.clearTimeout(t)
    }
    // key carries everything the request depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, key])

  if (!m) return null

  const current = preview && preview.key === key ? preview.data : null
  const warning = current ? advanceWarning(current) : null
  const amountError =
    amount === null ? null : amount === undefined ? (touched ? S.amountRequired : null) : amount === 0 ? S.amountZero : null

  const close = () => {
    if (!busy) onClose()
  }

  const save = async () => {
    setTouched(true)
    setSaveError(null)
    if (busy || partnerId == null || !amount) return
    setBusy(true)
    try {
      const text = note.trim() || null
      if (editing) {
        // Only what changed: an unchanged day keeps the stored time of day.
        const patch: PartnerMovementUpdate = {}
        if (kind !== editing.kind) patch.kind = kind
        if (amount !== editing.amount) patch.amount = amount
        if (date !== editing.day) patch.movement_date = date
        if (text !== editing.note) patch.note = text
        if (Object.keys(patch).length > 0) await updatePartnerMovement(editing.id, patch)
      } else {
        await createPartnerMovement({ partner_id: partnerId, kind, amount, movement_date: date, note: text })
      }
      onSaved()
    } catch (e) {
      setSaveError({ message: errorText(e), code: (e instanceof ApiError && e.code) || "UNKNOWN" })
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={editing ? S.editMovementTitle : S.addMovementTitle}
      busy={busy}
      footer={
        <>
          <Btn
            variant="primary"
            size={mobile ? "lg" : "md"}
            className={mobile ? "grow" : undefined}
            disabled={busy || amount === null}
            aria-busy={busy || undefined}
            onClick={() => void save()}
          >
            {busy && <Loader2 className="size-4 animate-spin" />}
            {S.save}
          </Btn>
          <Btn size={mobile ? "lg" : "md"} disabled={busy} onClick={close}>
            {S.cancel}
          </Btn>
        </>
      }
    >
      {saveError && <SaveError {...saveError} />}
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="mv-partner">{S.partner}</Label>
        <select
          id="mv-partner"
          value={partnerId ?? ""}
          disabled={!!editing}
          onChange={(e) => setPartnerId(e.target.value ? Number(e.target.value) : null)}
          className={textInputClass(mobile, touched && partnerId == null)}
        >
          <option value="">{S.choosePartner}</option>
          {partners.map((p) => (
            <option key={p.partner_id} value={p.partner_id}>
              {p.is_active ? p.name : `${p.name} (${S.inactive})`}
            </option>
          ))}
        </select>
        {touched && partnerId == null && <InlineMessage severity="error">{S.partnerRequired}</InlineMessage>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Segment<Kind>
          value={kind}
          options={[
            ["WITHDRAWAL", S.withdrawal],
            ["DEPOSIT", S.deposit],
          ]}
          onChange={setKind}
          label={S.kindLabel}
          mobile={mobile}
        />
        {kind === "DEPOSIT" && <Help>{S.depositHelp}</Help>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="mv-amount">{S.amount}</Label>
        <MoneyInput
          id="mv-amount"
          allowEmpty
          value={amount}
          onValue={(n) => setAmount(n)}
          tone={amountError ? "error" : null}
          aria-invalid={!!amountError || undefined}
          className={mobile ? "h-12" : undefined}
        />
        {amountError && <InlineMessage severity="error">{amountError}</InlineMessage>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="mv-date">{S.date}</Label>
        <DateField id="mv-date" value={date} today={today} onChange={setDate} todayLabel={S.today} mobile={mobile} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="mv-note" optional>
          {S.note}
        </Label>
        <input id="mv-note" dir="auto" value={note} onChange={(e) => setNote(e.target.value)} className={textInputClass(mobile)} />
      </div>
      {current && (
        <div className="flex items-center justify-between gap-3 rounded-[10px] bg-surface-2 px-4 py-3 text-[13px]">
          <span className="text-text-3">{S.balanceAfter}</span>
          <span>
            <span className="text-text-3">{current.balance_after < 0 ? `${S.advance} ` : ""}</span>
            <Money value={Math.abs(current.balance_after)} className="font-bold" />
          </span>
        </div>
      )}
      {warning && (
        <Alert tone="warn" icon="triangle">
          {advanceWarningText(warning)}
        </Alert>
      )}
    </DrawerShell>
  )
}
