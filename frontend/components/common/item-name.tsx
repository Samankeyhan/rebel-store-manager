import { cn } from "@/lib/utils"

/**
 * A name or note typed by the user. It may be very long and have no spaces, and must never widen the page.
 * Cards, dialogs and lists wrap it; `truncate` (table cells, buttons, chips) keeps one line with the whole text as a tooltip.
 */
export function ItemName({ children, truncate, className }: { children: string; truncate?: boolean; className?: string }) {
  if (!truncate) return <span className={cn("min-w-0 whitespace-normal [overflow-wrap:anywhere]", className)}>{children}</span>
  return (
    <span title={children} className={cn("block max-w-[260px] min-w-0 truncate", className)}>
      {children}
    </span>
  )
}
