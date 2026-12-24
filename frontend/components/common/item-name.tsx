import { cn } from "@/lib/utils"

/**
 * A name or note typed by the user. It may be very long and have no spaces, and must never widen the page.
 * Cards, dialogs and lists wrap it; `truncate` (table cells, buttons, chips) keeps one line with the whole text as a tooltip.
 */
export function ItemName({ children, truncate, fill, className }: { children: string; truncate?: boolean; fill?: boolean; className?: string }) {
  // fill: the name in a table's w-full column. It asks for little, then takes whatever room the other columns leave.
  if (fill) return <span title={children} className={cn("block w-32 min-w-full truncate", className)}>{children}</span>
  if (!truncate) return <span className={cn("min-w-0 whitespace-normal [overflow-wrap:anywhere]", className)}>{children}</span>
  return (
    <span title={children} className={cn("block max-w-[260px] min-w-0 truncate", className)}>
      {children}
    </span>
  )
}
