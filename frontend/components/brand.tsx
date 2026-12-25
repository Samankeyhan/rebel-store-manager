import logo from "@/branding/logo.svg"
import { cn } from "@/lib/utils"

/** The logo slot (login page, sidebar): branding/logo.svg. The app's name always stands next to it, so it has no alt text. */
export function BrandMark({ className }: { className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element -- a static export has no image optimizer
  return <img src={logo.src} alt="" className={cn("size-8 shrink-0 object-contain", className)} />
}
