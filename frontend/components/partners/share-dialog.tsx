"use client"

// writes: opened only from components/partners/partners-page.tsx
import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { Loader2, UserPlus, X } from "lucide-react"
import { DrawerShell, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Help, InlineMessage, Label } from "@/components/record-sale/primitives"
import { ApiError, getProfitToComeShares, saveShareSet, type PartnerBalance, type ProfitToComeShares, type ShareSets } from "@/lib/api"
import { jalaliMonthName } from "@/lib/jalali"
import {
  HUNDRED_PERCENT,
  bpText,
  isNameTaken,
  parsePercent,
  setInForce,
  shareMonthOptions,
  splitState,
  totalBp,
  type MonthKey,
} from "@/lib/partners"
import { cn } from "@/lib/utils"
import { S, percentErrorText } from "./copy"
import { ProfitToComeLine } from "./profit-to-come-line"
import { errorText } from "./shared"

type NewRow = { key: number; name: string; pct: string }

const monthValue = (m: MonthKey) => `${m.year}-${m.month}`

/** The profit-to-come line under a partner whose share this save would change or drop (nothing otherwise). */
function GapLine({ toCome, partnerId, newBp }: { toCome: ProfitToComeShares; partnerId: number; newBp: number }) {
  const now = toCome.partners.find((p) => p.partner_id === partnerId)
  if (!now || now.share_bp === newBp || now.amount <= 0) return null
  return <ProfitToComeLine amount={now.amount} becomes={newBp === 0 ? "current" : "new"} />
}

/**
 * «تغییر سهم‌ها»: the whole set of shares from one Jalali month on, new
 * partners included, saved in one request. An empty or zero row leaves that
 * partner out. «ذخیره» only at exactly 100.
 */
export function ShareDialog({
  open,
  shares,
  partners,
  mobile,
  onClose,
  onSaved,
}: {
  open: boolean
  shares: ShareSets
  partners: PartnerBalance[]
  mobile: boolean
  onClose: () => void
  onSaved: () => void
}) {
  const [month, setMonth] = React.useState<MonthKey>({ year: shares.current_jalali_year, month: shares.current_jalali_month })
  const [texts, setTexts] = React.useState<Record<number, string>>({})
  const [added, setAdded] = React.useState<NewRow[]>([])
  const [touched, setTouched] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  const nextKey = React.useRef(0)
  // For information only: what each partner's current share of the profit still to come is (null while loading or on failure).
  const [toCome, setToCome] = React.useState<ProfitToComeShares | null>(null)
  React.useEffect(() => {
    if (!open) return
    let cancelled = false
    getProfitToComeShares().then(
      (d) => !cancelled && setToCome(d),
      () => !cancelled && setToCome(null)
    )
    return () => {
      cancelled = true
    }
  }, [open])

  const active = partners.filter((p) => p.is_active === 1)
  const prefill = (at: MonthKey) => {
    const lines = setInForce(shares.sets, at)?.lines ?? []
    return Object.fromEntries(
      active.map((p) => {
        const line = lines.find((l) => l.partner_id === p.partner_id)
        return [p.partner_id, line ? bpText(line.basis_points) : ""]
      })
    )
  }

  const [wasOpen, setWasOpen] = React.useState(false)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      const now = { year: shares.current_jalali_year, month: shares.current_jalali_month }
      setMonth(now)
      setTexts(prefill(now))
      setAdded([])
      setTouched(false)
      setSaveError(null)
    }
  }

  const rowValue = (text: string) => (text.trim() === "" ? { bp: 0, error: null } : parsePercent(text))
  const parsed = new Map(active.map((p) => [p.partner_id, rowValue(texts[p.partner_id] ?? "")]))
  const addedParsed = added.map((r) => ({ ...r, value: parsePercent(r.pct) }))
  const total = totalBp([...[...parsed.values()].map((r) => r.bp), ...addedParsed.map((r) => (r.value.bp ? r.value.bp : null))])
  const state = splitState(total)

  const nameError = (row: NewRow) => {
    const name = row.name.trim()
    if (!name) return touched ? S.nameRequired : null
    const others = added.filter((r) => r.key !== row.key)
    return isNameTaken(name, [...partners, ...others]) ? S.nameTaken : null
  }
  const canSave = !busy && state === "ok" && addedParsed.every((r) => r.name.trim() && !nameError(r))

  const close = () => {
    if (!busy) onClose()
  }

  const save = async () => {
    setTouched(true)
    setSaveError(null)
    if (!canSave) return
    setBusy(true)
    try {
      await saveShareSet({
        jalali_year: month.year,
        jalali_month: month.month,
        lines: active
          .map((p) => ({ partner_id: p.partner_id, basis_points: parsed.get(p.partner_id)?.bp ?? 0 }))
          .filter((l) => l.basis_points > 0),
        new_partners: addedParsed.map((r) => ({ name: r.name.trim(), basis_points: r.value.bp as number })),
      })
      onSaved()
    } catch (e) {
      setSaveError({ message: errorText(e), code: (e instanceof ApiError && e.code) || "UNKNOWN" })
    } finally {
      setBusy(false)
    }
  }

  const percentInput = (id: string, label: string, text: string, onText: (t: string) => void, bad: boolean) => (
    <div className="relative w-28 shrink-0">
      <input
        id={id}
        inputMode="decimal"
        autoComplete="off"
        dir="ltr"
        value={text}
        aria-label={S.percentAria(label)}
        aria-invalid={bad || undefined}
        onChange={(e) => onText(e.target.value)}
        onFocus={(e) => e.currentTarget.select()}
        className={cn(textInputClass(mobile, bad), "pe-7 text-end tabular-nums")}
      />
      <span className="pointer-events-none absolute end-2.5 top-1/2 -translate-y-1/2 text-xs text-text-3">٪</span>
    </div>
  )

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && close()}
      mobile={mobile}
      title={S.sharesTitle}
      busy={busy}
      footer={
        <>
          <Btn
            variant="primary"
            size={mobile ? "lg" : "md"}
            className={mobile ? "grow" : undefined}
            disabled={!canSave}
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
      <Help>{S.sharesHelp}</Help>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sh-month">{S.startMonth}</Label>
        <select
          id="sh-month"
          value={monthValue(month)}
          onChange={(e) => {
            const [year, m] = e.target.value.split("-").map(Number)
            const at = { year, month: m }
            setMonth(at)
            setTexts(prefill(at))
          }}
          className={textInputClass(mobile)}
        >
          {shareMonthOptions(shares.current_jalali_year, shares.current_jalali_month, shares.sets.length > 0).map((m) => (
            <option key={monthValue(m)} value={monthValue(m)}>
              {jalaliMonthName(m.year, m.month)}
            </option>
          ))}
        </select>
      </div>
      <section className="flex flex-col gap-3">
        {active.map((p) => {
          const r = parsed.get(p.partner_id)
          const id = `sh-pct-${p.partner_id}`
          return (
            <div key={p.partner_id} className="flex flex-col gap-1">
              <div className="flex items-center justify-between gap-3">
                <label htmlFor={id} dir="auto" className="min-w-0 text-[13px] font-semibold">
                  <ItemName>{p.name}</ItemName>
                </label>
                {percentInput(id, p.name, texts[p.partner_id] ?? "", (t) => setTexts((x) => ({ ...x, [p.partner_id]: t })), !!r?.error)}
              </div>
              {r?.error && <InlineMessage severity="error">{percentErrorText(r.error)}</InlineMessage>}
              {!r?.error && r && toCome && <GapLine toCome={toCome} partnerId={p.partner_id} newBp={r.bp} />}
            </div>
          )
        })}
        {addedParsed.map((row) => {
          const error = nameError(row)
          const set = (patch: Partial<NewRow>) => setAdded((rows) => rows.map((r) => (r.key === row.key ? { ...r, ...patch } : r)))
          const badPct = !!row.pct && (!!row.value.error || row.value.bp === 0)
          return (
            <div key={row.key} className="flex flex-col gap-1">
              <div className="flex items-center gap-2">
                <input
                  dir="auto"
                  value={row.name}
                  placeholder={S.name}
                  aria-label={S.name}
                  aria-invalid={!!error || undefined}
                  onChange={(e) => set({ name: e.target.value })}
                  className={cn(textInputClass(mobile, !!error), "min-w-0 grow")}
                />
                <Btn
                  variant="ghost"
                  size="sm"
                  className="size-8 px-0"
                  aria-label={S.removeRow}
                  onClick={() => setAdded((rows) => rows.filter((r) => r.key !== row.key))}
                >
                  <X className="size-4" />
                </Btn>
                {percentInput(`sh-new-${row.key}`, row.name || S.addPartner, row.pct, (t) => set({ pct: t }), badPct)}
              </div>
              {error && <InlineMessage severity="error">{error}</InlineMessage>}
              {badPct && <InlineMessage severity="error">{percentErrorText(row.value.error ?? "range")}</InlineMessage>}
            </div>
          )
        })}
        <Btn
          size={mobile ? "lg" : "md"}
          onClick={() => {
            nextKey.current += 1
            const key = nextKey.current
            setAdded((rows) => [...rows, { key, name: "", pct: "" }])
          }}
        >
          <UserPlus className="size-4" aria-hidden />
          {S.addPartner}
        </Btn>
      </section>
      <div
        role="status"
        className={cn(
          "flex flex-wrap items-center justify-between gap-2 rounded-[10px] border px-4 py-2.5 text-[13px]",
          state === "ok" ? "border-transparent bg-profit-soft" : "border-loss-border bg-loss-soft"
        )}
      >
        <span className="font-semibold">
          {S.total}: {total === null ? S.nil : S.percent(bpText(total))}
        </span>
        <span className={state === "ok" ? "text-profit" : "text-loss"}>
          {state === "ok"
            ? S.totalOk
            : state === "invalid"
              ? S.totalInvalid
              : state === "under"
                ? S.totalUnder(bpText(HUNDRED_PERCENT - (total as number)))
                : S.totalOver(bpText((total as number) - HUNDRED_PERCENT))}
        </span>
      </div>
    </DrawerShell>
  )
}
