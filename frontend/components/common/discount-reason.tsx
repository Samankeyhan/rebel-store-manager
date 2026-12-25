"use client"

import * as React from "react"
import { InlineMessage, Label, inputClass } from "@/components/record-sale/primitives"
import type { DiscountReason } from "@/lib/api"
import type { ReasonChoice } from "@/lib/order-discount"
import { DR } from "./copy"

const NONE = ""
const OTHER = "other"

/** «نوع تخفیف»: an amount («نقدی») or a percent («درصدی»). `none` adds a first choice for neither (Settings). */
export function DiscountTypeField<T extends "amount" | "percent" | "none">({
  id,
  value,
  onChange,
  label = DR.type,
  none,
  className,
}: {
  id: string
  value: T
  onChange: (value: T) => void
  label?: string
  none?: string
  className?: string
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={id} className="text-xs">
        {label}
      </Label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value as T)} className={inputClass(null, className)}>
        {none && <option value="none">{none}</option>}
        <option value="amount">{DR.typeAmount}</option>
        <option value="percent">{DR.typePercent}</option>
      </select>
    </div>
  )
}

/**
 * The reason of a discount (a line's or the order's): a preset of Settings → «دلایل تخفیف», «سایر» with a typed text,
 * or none. An inactive preset is listed only while this discount already has it. `reasons` null = the list could not
 * be loaded: only a typed text is possible (one with a preset's name still becomes that preset on the server).
 */
export function DiscountReasonField({
  id,
  reasons,
  value,
  onChange,
  className,
}: {
  id: string
  reasons: DiscountReason[] | null
  value: ReasonChoice
  onChange: (choice: ReasonChoice) => void
  /** The height of the controls. */
  className?: string
}) {
  const [typing, setTyping] = React.useState(value.reasonId == null && value.reason !== "")
  // The preset this discount had when the field opened stays on offer, so choosing another one can be undone.
  const [initialId] = React.useState(value.reasonId)
  const listed = (reasons ?? []).filter((r) => r.is_active === 1 || r.id === value.reasonId || r.id === initialId)
  const unknown = value.reasonId != null && !listed.some((r) => r.id === value.reasonId)
  const typed = typing && value.reasonId == null
  const selected = value.reasonId != null ? String(value.reasonId) : typed ? OTHER : NONE
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={id} optional className="text-xs">
        {DR.label}
      </Label>
      <select
        id={id}
        value={selected}
        onChange={(e) => {
          const next = e.target.value
          setTyping(next === OTHER)
          onChange({ reasonId: next === NONE || next === OTHER ? null : Number(next), reason: "" })
        }}
        className={inputClass(null, className)}
      >
        <option value={NONE}>{DR.none}</option>
        {listed.map((r) => (
          <option key={r.id} value={r.id}>
            {r.is_active === 1 ? r.name : DR.inactive(r.name)}
          </option>
        ))}
        {unknown && <option value={String(value.reasonId)}>{DR.kept}</option>}
        <option value={OTHER}>{DR.other}</option>
      </select>
      {typed && (
        <input
          aria-label={DR.typedAria}
          value={value.reason}
          maxLength={500}
          onChange={(e) => onChange({ reasonId: null, reason: e.target.value })}
          placeholder={DR.placeholder}
          className={inputClass(null, className)}
        />
      )}
      {reasons === null && (
        <InlineMessage severity="warn">
          <span className="min-w-0 flex-1">{DR.loadFailed}</span>
        </InlineMessage>
      )}
    </div>
  )
}
