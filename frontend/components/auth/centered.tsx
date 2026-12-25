import { BrandMark } from "@/components/brand"
import { APP_NAME } from "@/lib/brand"
import { cardClass } from "@/components/record-sale/primitives"
import { cn } from "@/lib/utils"

/** A screen without the menu: the logo, the app's name and one card. */
export function Centered({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 bg-surface-2 px-4 py-10">
      <div className="flex flex-col items-center gap-3">
        <BrandMark className="size-16 rounded-2xl" />
        <div className="text-lg font-bold text-heading">{APP_NAME}</div>
      </div>
      <section aria-labelledby="centered-title" className={cn(cardClass, "flex w-full max-w-[400px] flex-col gap-5 p-6")}>
        <h1 id="centered-title" className="text-base font-bold text-heading">
          {title}
        </h1>
        {children}
      </section>
    </main>
  )
}

/** While the session is being asked for: the logo alone, so nothing of the app shows before the login. */
export function Splash({ label }: { label: string }) {
  return (
    <main aria-busy="true" aria-label={label} className="flex min-h-dvh items-center justify-center bg-surface-2">
      <BrandMark className="size-16 animate-pulse rounded-2xl motion-reduce:animate-none" />
    </main>
  )
}
