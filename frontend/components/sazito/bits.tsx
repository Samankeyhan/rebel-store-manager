"use client"

import * as React from "react"
import { ChevronDown } from "lucide-react"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ItemName } from "@/components/common/item-name"
import { ApiError } from "@/lib/api"
import { isStale } from "@/lib/sazito"
import { cn } from "@/lib/utils"

export type Problem = { message: string; code: string | null }

/** The Persian text of a refusal (lib/api.ts put it on `message`); `fallback` when the server was not reached. */
export function problemOf(e: unknown, fallback: string): Problem {
  if (e instanceof ApiError && e.status > 0) return { message: e.message, code: e.code ?? `SAZITO_${e.status}` }
  return { message: fallback, code: "NET_TIMEOUT" }
}

/** The code of a refusal that means the card is old; null for any other error. */
export function staleCode(e: unknown) {
  const code = e instanceof ApiError ? e.code : null
  return isStale(code) ? code : null
}

export type Option = { value: string; name: string; extra?: React.ReactNode }

/** One choice out of a short list. Names are the shop's own and may be long, so they wrap in the list. */
export function ChoiceMenu({
  id,
  label,
  value,
  options,
  placeholder,
  onChange,
  disabled,
  missing,
  mobile,
}: {
  id?: string
  label: string
  value: string | null
  options: Option[]
  placeholder: string
  onChange: (value: string) => void
  disabled?: boolean
  /** Still to be answered: the border says so. */
  missing?: boolean
  mobile: boolean
}) {
  const chosen = options.find((o) => o.value === value)
  return (
    <DropdownMenu dir="rtl">
      <DropdownMenuTrigger asChild>
        <button
          id={id}
          type="button"
          aria-label={label}
          disabled={disabled}
          className={cn(
            "flex w-full min-w-0 cursor-pointer items-center justify-between gap-2 rounded-lg border border-border-strong bg-card px-3 text-start text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/30 disabled:cursor-not-allowed disabled:opacity-60",
            mobile ? "min-h-12 py-1.5" : "min-h-10 py-1",
            missing && "border-warn"
          )}
        >
          <ItemName className={cn(chosen ? "font-semibold" : "text-text-3")}>{chosen?.name ?? placeholder}</ItemName>
          <span className="flex shrink-0 items-center gap-2 text-xs text-text-3">
            {chosen?.extra}
            <ChevronDown className="size-3.5" aria-hidden />
          </span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-[var(--radix-dropdown-menu-trigger-width)] min-w-[240px] overflow-y-auto">
        <DropdownMenuRadioGroup value={value ?? ""} onValueChange={onChange}>
          {options.map((o) => (
            <DropdownMenuRadioItem key={o.value} value={o.value} className={mobile ? "min-h-11" : undefined}>
              <span className="flex min-w-0 grow items-center justify-between gap-3">
                <ItemName>{o.name}</ItemName>
                {o.extra && <span className="shrink-0 text-xs text-text-3">{o.extra}</span>}
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
