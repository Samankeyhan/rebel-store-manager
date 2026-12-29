import { Money } from "@/components/common/money"
import { cn } from "@/lib/utils"
import { P } from "./copy"

/** What a product costs to make today, its label under the amount: beside it, a table's column would take the room of the names. */
export function RecipeCost({ cost, second = false }: { cost: number; /** Under the average: smaller. */ second?: boolean }) {
  return (
    <span className="inline-flex flex-col leading-tight">
      <Money value={cost} className={second ? "text-xs text-text-2" : undefined} />
      <span className={cn("text-text-3", second ? "text-[11px]" : "text-xs")}>{P.tagEstimate}</span>
    </span>
  )
}
