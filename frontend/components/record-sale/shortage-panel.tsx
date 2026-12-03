"use client"

import type { StockCheck } from "@/lib/api"
import { waitingStatus, type Overlap } from "@/lib/awaiting"
import { formatQuantity } from "@/lib/persian-numbers"
import { Alert, Btn } from "./primitives"
import { T } from "./copy"

/**
 * «کمبود موجودی»: the sale form's answer when the stock does not cover the sale (accounting-rules section 25). It lists
 * every product and material that is short and offers «ثبت در انتظار متریال»: the sale and its payment are recorded,
 * nothing is taken from stock yet, and nothing reaches a report until «ساخت و ارسال».
 */
export function ShortagePanel({
  check,
  status,
  disabled,
  saving,
  onRecord,
}: {
  check: StockCheck
  /** The form's status: COMPLETED waits as PAID, a DRAFT cannot wait. */
  status: string
  /** The rest of the form is not valid (or a save is running). */
  disabled: boolean
  saving: boolean
  onRecord: () => void
}) {
  const canWait = waitingStatus(status) != null
  return (
    <Alert tone="warn" icon="triangle" title={T.shortTitle} className="max-sm:px-3">
      <div className="flex flex-col gap-2.5">
        <p>{T.shortLead}</p>
        <ul className="flex flex-col gap-1.5 ps-1">
          {check.shortages.map((s) => (
            <li key={`${s.item_type}:${s.item_id}`} className="flex flex-col gap-0.5">
              <span className="font-medium tabular-nums">
                {T.shortRow(
                  s.item_name,
                  formatQuantity(s.needed),
                  formatQuantity(s.available),
                  formatQuantity(s.missing),
                  s.unit === "piece" ? "عدد" : s.unit
                )}
              </span>
              <span className="text-xs text-text-2">
                {s.sources.map((src) => T.shortSource[src] ?? src).join(" · ")}
                {s.waiting_demand > 0
                  ? ` — ${T.shortSpoken(formatQuantity(s.waiting_demand), s.unit === "piece" ? "عدد" : s.unit)}`
                  : ""}
              </span>
            </li>
          ))}
        </ul>
        {check.no_cost.map((p) => (
          <p key={p.product_id} className="text-xs text-text-2">
            {T.shortNoCost(p.product_name)}
          </p>
        ))}
        <p className="text-xs text-text-2">{T.shortPostage}</p>
        {status === "COMPLETED" && <p className="text-xs text-text-2">{T.shortCompleted}</p>}
        {!canWait && <p className="text-xs text-text-2">{T.shortDraft}</p>}
        {canWait && disabled && !saving && <p className="text-xs text-warn">{T.shortFormIncomplete}</p>}
        <Btn variant="primary" className="w-full sm:w-fit" disabled={!canWait || disabled || saving} onClick={onRecord}>
          {saving ? T.shortSaving : T.shortAction}
        </Btn>
      </div>
    </Alert>
  )
}

/** The warning (never a block): this sale takes stock that the orders waiting for materials also need. */
export function WaitingWarning({ overlaps }: { overlaps: Overlap[] }) {
  return (
    <Alert tone="warn" icon="triangle" title={T.warnTitle} className="max-sm:px-3">
      <div className="flex flex-col gap-1.5">
        {overlaps.map((o) => (
          <p key={o.name} className="tabular-nums">
            {T.warnRow(
              o.name,
              formatQuantity(Math.max(0, o.afterSale)),
              formatQuantity(o.waitingNeeds),
              o.unit === "piece" ? "عدد" : o.unit
            )}
          </p>
        ))}
        <p className="text-xs text-text-2">{T.warnNote}</p>
      </div>
    </Alert>
  )
}
