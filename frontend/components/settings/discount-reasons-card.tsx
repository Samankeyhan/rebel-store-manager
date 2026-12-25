"use client"

import * as React from "react"
import { Loader2, Pencil, Plus } from "lucide-react"
import { DiscountTypeField } from "@/components/common/discount-reason"
import { ItemName } from "@/components/common/item-name"
import { Money } from "@/components/common/money"
import { nameDuplicateMessage } from "@/components/common/copy"
import { badgeBase } from "@/components/common/status"
import { Alert, Btn, Help, InlineMessage, Label, MoneyInput, cardClass, inputClass } from "@/components/record-sale/primitives"
import { ApiError, createDiscountReason, listDiscountReasons, updateDiscountReason, type DiscountReason } from "@/lib/api"
import { duplicateEntity, isNameDuplicate } from "@/lib/error-codes"
import {
  capPercentText,
  defaultForm,
  defaultRequest,
  percentTextOf,
  sameDefault,
  type DefaultDiscount,
  type DefaultForm,
} from "@/lib/order-discount"
import { cn } from "@/lib/utils"
import { S } from "./copy"
import { WriteBtn } from "@/components/common/write-only"

type Load = { status: "loading" } | { status: "error" } | { status: "ready"; reasons: DiscountReason[] }

const messageOf = (e: unknown) =>
  e instanceof ApiError && isNameDuplicate(e) ? nameDuplicateMessage(duplicateEntity(e)) : e instanceof Error ? e.message : String(e)

type ReasonBody = { name: string; default_discount: Exclude<ReturnType<typeof defaultRequest>, undefined> }

/** The name of a reason and its optional default («تخفیف پیش‌فرض»: a type and a value). */
function ReasonForm({
  id,
  initial,
  submit,
  busy,
  error,
  mobile,
  onSubmit,
  onCancel,
}: {
  id: string
  initial: DiscountReason | null
  submit: string
  busy: boolean
  error: string | null
  mobile: boolean
  onSubmit: (body: ReasonBody) => void
  onCancel: () => void
}) {
  const [name, setName] = React.useState(initial?.name ?? "")
  const [form, setForm] = React.useState<DefaultForm>(() => defaultForm(initial?.default_discount))
  const [tried, setTried] = React.useState(false)
  const size = mobile ? "h-11" : "h-9"
  const request = defaultRequest(form)
  // An inexact amount already has its own message in MoneyInput.
  const valueError =
    !tried || request !== undefined
      ? null
      : form.mode === "percent"
        ? S.reasonPercentNeeded
        : form.amount === null
          ? null
          : S.reasonDefaultNeeded
  return (
    <form
      className="flex w-full flex-col gap-2.5"
      onSubmit={(e) => {
        e.preventDefault()
        setTried(true)
        if (name.trim() && !busy && request !== undefined) onSubmit({ name: name.trim(), default_discount: request })
      }}
    >
      <div className={cn("grid items-start gap-2.5", mobile ? "grid-cols-2" : "grid-cols-[minmax(0,1fr)_140px_170px]")}>
        <div className={cn("flex min-w-0 flex-col gap-1.5", mobile && "col-span-2")}>
          <Label htmlFor={id} className="text-xs">
            {S.reasonName}
          </Label>
          <input
            id={id}
            autoFocus
            maxLength={500}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={inputClass(error ? "error" : null, size)}
          />
        </div>
        <DiscountTypeField
          id={`${id}-type`}
          label={S.reasonDefault}
          none={S.reasonNoDefault}
          value={form.mode}
          onChange={(mode) => setForm({ ...form, mode })}
          className={size}
        />
        {form.mode !== "none" && (
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${id}-value`} className="text-xs">
              {form.mode === "amount" ? S.reasonDefaultAmount : S.reasonDefaultPercent}
            </Label>
            {form.mode === "amount" ? (
              <MoneyInput
                id={`${id}-value`}
                value={form.amount}
                onValue={(amount) => setForm({ ...form, amount: amount ?? null })}
                tone={valueError ? "error" : null}
                className={size}
              />
            ) : (
              <input
                id={`${id}-value`}
                inputMode="decimal"
                autoComplete="off"
                value={form.percentText}
                aria-invalid={!!valueError || undefined}
                onChange={(e) => setForm({ ...form, percentText: capPercentText(e.target.value).text })}
                className={inputClass(valueError ? "error" : null, cn("tabular-nums", size))}
              />
            )}
          </div>
        )}
      </div>
      {form.mode !== "none" && <Help>{S.reasonDefaultHelp}</Help>}
      {(valueError || error) && <InlineMessage severity="error">{valueError ?? error}</InlineMessage>}
      <div className="flex items-center gap-2">
        <Btn type="submit" size="sm" variant="primary" className={size} disabled={!name.trim() || busy}>
          {busy && <Loader2 className="size-3.5 animate-spin" />}
          {submit}
        </Btn>
        <Btn size="sm" variant="ghost" className={size} disabled={busy} onClick={onCancel}>
          {S.reasonCancel}
        </Btn>
      </div>
    </form>
  )
}

/** «پیش‌فرض: ۱۰٪» beside a reason's name; nothing without a default. */
function DefaultLabel({ value }: { value: DefaultDiscount | null }) {
  if (!value) return null
  return (
    <span className="text-xs whitespace-nowrap text-text-3">
      {S.reasonDefaultIs}{" "}
      {value.amount != null ? <Money value={value.amount} /> : <span className="tabular-nums">{percentTextOf(value.percent_bps ?? 0)}٪</span>}
    </span>
  )
}

/**
 * «دلایل تخفیف»: the preset reasons the sale form offers. Each action saves at once (not part of the settings draft).
 * A rename shows on every discount that has the reason; a deactivated one stays on them and is no longer offered.
 */
export function DiscountReasonsCard({ mobile, onToast }: { mobile: boolean; onToast: (text: string) => void }) {
  const [load, setLoad] = React.useState<Load>({ status: "loading" })
  const [attempt, setAttempt] = React.useState(0)
  /** The row being edited, "new" for the add form, or null. */
  const [editing, setEditing] = React.useState<number | "new" | null>(null)
  const [busy, setBusy] = React.useState<number | "new" | null>(null)
  const [formError, setFormError] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    let cancelled = false
    listDiscountReasons(true).then(
      (reasons) => !cancelled && setLoad({ status: "ready", reasons }),
      () => !cancelled && setLoad({ status: "error" })
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  const open = (target: number | "new" | null) => {
    setFormError(null)
    setError(null)
    setEditing(target)
  }
  const run = async (target: number | "new", request: () => Promise<DiscountReason>, toast: string, inForm: boolean) => {
    setBusy(target)
    setFormError(null)
    setError(null)
    try {
      const saved = await request()
      setLoad((l) =>
        l.status !== "ready"
          ? l
          : {
              status: "ready",
              reasons: l.reasons.some((r) => r.id === saved.id)
                ? l.reasons.map((r) => (r.id === saved.id ? saved : r))
                : [...l.reasons, saved],
            }
      )
      if (inForm) setEditing(null)
      onToast(toast)
    } catch (e) {
      if (inForm) setFormError(messageOf(e))
      else setError(messageOf(e))
    } finally {
      setBusy(null)
    }
  }

  const pad = mobile ? "px-3.5" : "px-5"
  return (
    <section id="reasons" aria-labelledby="st-reasons" className={cn(cardClass, "scroll-mt-20 overflow-hidden")}>
      <div className={cn("flex flex-wrap items-center justify-between gap-3 border-b border-border", pad, mobile ? "py-3" : "py-4")}>
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 id="st-reasons" className={cn("font-bold text-heading", mobile ? "text-sm" : "text-base leading-[26px]")}>
            {S.reasonsTitle}
          </h2>
          <span className="text-xs text-text-3">{S.reasonsCaption}</span>
        </div>
        <WriteBtn size="sm" variant="primary" disabled={load.status !== "ready" || editing === "new"} onClick={() => open("new")}>
          <Plus className="size-4" />
          {S.reasonAdd}
        </WriteBtn>
      </div>
      {error && (
        <div className={cn(pad, "pt-3")}>
          <Alert tone="err">{error}</Alert>
        </div>
      )}
      {editing === "new" && (
        <div className={cn(pad, "border-b border-border py-3")}>
          <ReasonForm
            id="reason-new"
            initial={null}
            submit={S.reasonSaveNew}
            busy={busy === "new"}
            error={formError}
            mobile={mobile}
            onCancel={() => open(null)}
            onSubmit={(body) => void run("new", () => createDiscountReason(body), S.reasonAdded(body.name), true)}
          />
        </div>
      )}
      {load.status === "loading" && <p className={cn(pad, "py-4 text-[13px] text-text-3")}>{S.reasonsLoading}</p>}
      {load.status === "error" && (
        <div className={cn(pad, "py-4")}>
          <Alert
            tone="err"
            action={
              <Btn
                size="sm"
                onClick={() => {
                  setLoad({ status: "loading" })
                  setAttempt((a) => a + 1)
                }}
              >
                {S.retry}
              </Btn>
            }
          >
            {S.reasonsError}
          </Alert>
        </div>
      )}
      {load.status === "ready" && load.reasons.length === 0 && (
        <p className={cn(pad, "py-4 text-[13px] text-text-3")}>{S.reasonsEmpty}</p>
      )}
      {load.status === "ready" && load.reasons.length > 0 && (
        <ul className="m-0 list-none p-0">
          {load.reasons.map((r) => (
            <li key={r.id} className={cn(pad, "flex min-h-12 items-center justify-between gap-3 border-b border-border py-2 last:border-b-0")}>
              {editing === r.id ? (
                <ReasonForm
                  id={`reason-${r.id}`}
                  initial={r}
                  submit={S.reasonSave}
                  busy={busy === r.id}
                  error={formError}
                  mobile={mobile}
                  onCancel={() => open(null)}
                  onSubmit={(body) => {
                    // Only what changed is sent.
                    const patch = {
                      ...(body.name !== r.name ? { name: body.name } : {}),
                      ...(sameDefault(body.default_discount, r.default_discount) ? {} : { default_discount: body.default_discount }),
                    }
                    if (Object.keys(patch).length === 0) open(null)
                    else void run(r.id, () => updateDiscountReason(r.id, patch), S.reasonSaved(body.name), true)
                  }}
                />
              ) : (
                <>
                  <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                    <ItemName className={cn("text-sm font-semibold", r.is_active !== 1 && "text-text-3")}>{r.name}</ItemName>
                    {r.is_active !== 1 && <span className={cn(badgeBase, "bg-surface-2 text-text-3")}>{S.reasonInactive}</span>}
                    <DefaultLabel value={r.default_discount} />
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5">
                    <WriteBtn size="sm" variant="ghost" aria-label={S.reasonEditAria(r.name)} disabled={busy === r.id} onClick={() => open(r.id)}>
                      <Pencil className="size-3.5" />
                      {!mobile && S.reasonEdit}
                    </WriteBtn>
                    <WriteBtn
                      size="sm"
                      variant="ghost"
                      className={cn(r.is_active === 1 && "text-loss")}
                      disabled={busy === r.id}
                      onClick={() =>
                        void run(
                          r.id,
                          () => updateDiscountReason(r.id, { is_active: r.is_active !== 1 }),
                          r.is_active === 1 ? S.reasonDeactivated(r.name) : S.reasonReactivated(r.name),
                          false
                        )
                      }
                    >
                      {busy === r.id && <Loader2 className="size-3.5 animate-spin" />}
                      {r.is_active === 1 ? S.reasonDeactivate : S.reasonReactivate}
                    </WriteBtn>
                  </span>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
