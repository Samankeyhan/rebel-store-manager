"use client"

import { currencyLabel, formatMoneyNumber, formatUnitCostNumber } from "@/lib/money"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"

/**
 * A money VALUE: the amount in the display currency with its unit, kept on
 * one line. `value` is integer Rial (straight from the API); Toman shows one
 * decimal digit only when needed (lib/money.ts). The number is
 * bidi-isolated so a minus (LRM + U+2212) stays on the digits' left whatever
 * text surrounds it. The unit is small and muted by default (dense tables);
 * `plainUnit` makes it inherit the text's own size/weight/colour; pass
 * `unitClassName` to adjust it, or `unit={false}` only where the unit already
 * sits right next to the figure. `plus` writes «+» before a positive figure (a difference, such as a change in worth),
 * inside the same isolated number, so it sits on the digits' left like the minus.
 */
export function Money({
  value,
  unit = true,
  className,
  unitClassName,
  plainUnit = false,
  plus = false,
}: {
  value: number
  unit?: boolean
  plainUnit?: boolean
  plus?: boolean
  className?: string
  unitClassName?: string
}) {
  const currency = useCurrency()
  return (
    <span className={cn("whitespace-nowrap", className)}>
      <span dir="ltr" className="tabular-nums">
        {plus && value > 0 ? "\u200E+" : ""}
        {formatMoneyNumber(value, currency)}
      </span>
      {unit && (
        <>
          {" "}
          <span className={cn(!plainUnit && "text-[0.8em] font-medium text-text-3", unitClassName)}>{currencyLabel(currency)}</span>
        </>
      )}
    </span>
  )
}

/**
 * A material's cost as the price of one unit (lib/money.ts formatUnitCost): `value` is the stored cost, the price of
 * `costPer` units. The unit is written after it only for a material whose cost is per 1000: «۱۲٬۳۴۵٫۴ تومان / میلی‌لیتر».
 */
export function UnitCost({ value, costPer, unit, className, plainUnit = false }: { value: number; costPer: number; unit?: string; className?: string; plainUnit?: boolean }) {
  const currency = useCurrency()
  if (costPer === 1) return <Money value={value} className={className} plainUnit={plainUnit} />
  return (
    <span className={cn("whitespace-nowrap", className)}>
      <span dir="ltr" className="tabular-nums">
        {formatUnitCostNumber(value, costPer, currency)}
      </span>{" "}
      <span className={cn(!plainUnit && "text-[0.8em] font-medium text-text-3")}>
        {currencyLabel(currency)}
        {unit && ` / ${unit}`}
      </span>
    </span>
  )
}
