import { Disc3 } from "lucide-react"
import { cn } from "@/lib/utils"

export const APP_NAME = "ربل استور"

/** The logo slot. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <div className={cn("flex aspect-square size-8 items-center justify-center rounded-lg bg-brand-red text-white", className)}>
      <Disc3 className="size-[62%]" aria-hidden />
    </div>
  )
}
