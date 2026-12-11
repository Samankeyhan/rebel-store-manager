"use client"

import * as React from "react"
import { Loader2 } from "lucide-react"
import { Money } from "@/components/common/money"
import { Alert, Btn } from "@/components/record-sale/primitives"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { ApiError } from "@/lib/api"
import { classifyPartnerError } from "@/lib/partners"
import { jalaliMonthName } from "@/lib/jalali"
import { cn } from "@/lib/utils"
import { S, refusalText } from "./copy"

export const monthName = (m: { jalali_year: number; jalali_month: number }) => jalaliMonthName(m.jalali_year, m.jalali_month)

/** Persian text for a failed request: the known refusals by code, else the server's message. */
export function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return String(e)
  const r = classifyPartnerError(e)
  if (r) return refusalText(r)
  return e.status === 0 ? S.errorBody : e.message
}

/** A balance with what it means: owed to the partner, or taken in advance. */
export function Balance({ value, className }: { value: number; className?: string }) {
  return (
    <span className={cn("flex flex-col items-end gap-0.5", className)}>
      <Money value={Math.abs(value)} className={cn("font-bold", value < 0 && "text-loss")} />
      <span className={cn("text-[11px] font-normal", value < 0 ? "text-loss" : "text-text-3")}>
        {value > 0 ? S.owed : value < 0 ? S.advance : S.even}
      </span>
    </span>
  )
}

/** A short yes/no dialog for an action that is not a hard delete. */
export function ConfirmDialog({
  open,
  title,
  confirmLabel,
  busy,
  error,
  children,
  onConfirm,
  onClose,
}: {
  open: boolean
  title: string
  confirmLabel: string
  busy: boolean
  error: string | null
  children: React.ReactNode
  onConfirm: () => void
  onClose: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent
        showCloseButton={false}
        style={{ maxWidth: "min(440px, calc(100% - 2rem))" }}
        className="w-full gap-0 overflow-hidden rounded-[14px] border border-border bg-card p-0 ring-0 sm:max-w-none"
      >
        <div className="border-b border-border px-6 py-4">
          <DialogTitle className="text-base font-bold text-heading">{title}</DialogTitle>
          <DialogDescription className="sr-only">{title}</DialogDescription>
        </div>
        <div className="flex flex-col gap-3 px-6 py-5 text-sm leading-7">
          {error && <Alert tone="err">{error}</Alert>}
          {children}
        </div>
        <div className="flex justify-start gap-2 border-t border-border bg-surface-2 px-6 py-4">
          <Btn variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={onConfirm}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {confirmLabel}
          </Btn>
          <Btn disabled={busy} onClick={onClose}>
            {S.cancel}
          </Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}
