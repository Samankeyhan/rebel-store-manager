"use client"

import * as React from "react"
import { Tag } from "lucide-react"
import { DiscountReasonField, DiscountTypeField } from "@/components/common/discount-reason"
import { Money } from "@/components/common/money"
import type { DiscountReason } from "@/lib/api"
import { capPercentText, orderDefaultFill, type OrderDiscountForm } from "@/lib/order-discount"
import { cn } from "@/lib/utils"
import { T } from "./copy"
import { moneyProps } from "./money-field"
import { Btn, Help, InlineMessage, Label, MoneyInput, inputClass } from "./primitives"
import type { Action, MoneyField } from "./state"

/**
 * «تخفیف کل فاکتور»: one discount on the whole sale, an amount (the default) or a percent of the lines after their own
 * discounts, with its reason. An entry above the maximum is lowered to it; a reason's default fills the type and value. The amount shown for a percent is a preview; the server computes and splits it.
 */
export function OrderDiscountBlock({
  form,
  amount,
  itemsNet,
  error,
  invalidMoney,
  reasons,
  dispatch,
  mobile,
  locked,
}: {
  form: OrderDiscountForm
  /** What it takes off now (derive.ts summary.orderDiscount). */
  amount: number
  /** The lines after their own discounts, without shipping: the most an amount can be. */
  itemsNet: number
  error: string | null
  invalidMoney: MoneyField[]
  reasons: DiscountReason[] | null
  dispatch: React.Dispatch<Action>
  mobile: boolean
  locked: boolean
}) {
  const max = Math.max(itemsNet, 0)
  /** The maximum an entry was just lowered to; null = the last entry was within it. */
  const [cappedAt, setCappedAt] = React.useState<number | null>(null)
  const patch = (p: Partial<OrderDiscountForm>) => dispatch({ type: "orderDiscount", patch: p })
  if (!form.open) {
    if (locked) return null
    return (
      <button
        type="button"
        onClick={() => patch({ open: true })}
        className={cn(
          "inline-flex cursor-pointer items-center gap-1.5 self-start rounded text-[13px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30",
          mobile && "min-h-11"
        )}
      >
        <Tag className="size-4" aria-hidden />
        {T.addOrderDiscount}
      </button>
    )
  }
  const height = mobile ? "h-11" : "h-10"
  return (
    <fieldset disabled={locked} className={cn("m-0 flex min-w-0 flex-col gap-3 rounded-lg border-0 bg-surface-2 p-3", locked && "opacity-60")}>
      <div className="flex items-center justify-between gap-3">
        <span className="flex items-center gap-1.5 text-[13px] font-bold text-heading">
          <Tag className="size-4" aria-hidden />
          {T.orderDiscount}
        </span>
        <Btn
          variant="ghost"
          size="sm"
          onClick={() => {
            setCappedAt(null)
            patch({ open: false })
          }}
        >
          {T.removeDiscount}
        </Btn>
      </div>
      <div className={cn("grid items-start gap-3", mobile ? "grid-cols-[112px_minmax(0,1fr)]" : "grid-cols-[120px_minmax(0,1fr)_minmax(0,1fr)]")}>
        <DiscountTypeField
          id="order-discount-type"
          value={form.mode}
          onChange={(mode) => {
            setCappedAt(null)
            patch({ mode })
          }}
          className={height}
        />
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="order-discount" className="text-xs">
            {form.mode === "amount" ? T.discountAmount : T.discountPercent}
          </Label>
          {form.mode === "amount" ? (
            <MoneyInput
              id="order-discount"
              {...moneyProps({ invalidMoney }, dispatch, "orderDiscount", form.amount, (n) => patch({ amount: n }))}
              maxRial={max}
              onCapped={(capped) => setCappedAt(capped ? max : null)}
              tone={error ? "error" : null}
              className={height}
            />
          ) : (
            <input
              id="order-discount"
              inputMode="decimal"
              autoComplete="off"
              value={form.percentText}
              placeholder={T.percentPlaceholder}
              aria-invalid={!!error || undefined}
              onChange={(e) => {
                const { text, capped } = capPercentText(e.target.value)
                setCappedAt(capped ? max : null)
                patch({ percentText: text })
              }}
              className={inputClass(error ? "error" : null, cn("tabular-nums", height))}
            />
          )}
          {error && (
            <InlineMessage severity="error">
              <span className="min-w-0 flex-1">{error}</span>
            </InlineMessage>
          )}
          {/* A cap belongs to the items total it was made at: when the items change, the note goes. */}
          {!error && cappedAt === max && (
            <InlineMessage severity="warn">
              <span className="min-w-0 flex-1">{form.mode === "amount" ? T.maxDiscount(max) : T.maxPercent}</span>
            </InlineMessage>
          )}
          {!error && form.mode === "percent" && (
            <Help>
              {T.percentAmount} <Money value={amount} className="font-bold text-foreground" />
            </Help>
          )}
        </div>
        <div className={cn("min-w-0", mobile && "col-span-2")}>
          <DiscountReasonField
            id="order-discount-reason"
            reasons={reasons}
            value={form}
            onChange={(choice) => {
              const preset = choice.reasonId != null ? reasons?.find((r) => r.id === choice.reasonId)?.default_discount : null
              const fill = orderDefaultFill(preset, max)
              if (fill.mode) setCappedAt(fill.amount !== undefined && fill.amount !== preset?.amount ? max : null)
              patch({ ...choice, ...fill })
            }}
            className={height}
          />
        </div>
      </div>
    </fieldset>
  )
}
