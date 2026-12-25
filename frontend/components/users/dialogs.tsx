"use client"

import * as React from "react"
import { Check, Copy, Loader2 } from "lucide-react"
import { SaveError } from "@/components/products/drawer-shell"
import { Alert, Btn } from "@/components/record-sale/primitives"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import type { OneTimePassword } from "@/lib/api"
import { U } from "./copy"
import { failureOf, type Failure } from "./failure"

const contentClass = "max-h-[85dvh] overflow-y-auto sm:max-w-[440px]"

/** The question before a reset, a deactivation or a reactivation; `run` does it, a refusal stays in the dialog. */
export function ConfirmDialog({
  title,
  body,
  warning,
  confirm,
  run,
  onClose,
}: {
  title: string
  body: string
  warning?: string
  confirm: string
  run: () => Promise<void>
  onClose: () => void
}) {
  const [busy, setBusy] = React.useState(false)
  const [failure, setFailure] = React.useState<Failure | null>(null)
  const go = async () => {
    setBusy(true)
    setFailure(null)
    try {
      await run()
    } catch (e) {
      setFailure(failureOf(e))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent showCloseButton={false} className={contentClass}>
        <DialogTitle className="text-base font-bold text-heading">{title}</DialogTitle>
        {failure && <SaveError {...failure} />}
        <DialogDescription className="leading-7">{body}</DialogDescription>
        {warning && <Alert tone="warn">{warning}</Alert>}
        <div className="flex gap-2">
          <Btn variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={go}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {confirm}
          </Btn>
          <Btn disabled={busy} onClick={onClose}>
            {U.cancel}
          </Btn>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** The one-time password, shown once: it closes only with its own button, not by a click beside it. */
export function OneTimePasswordDialog({ made, onClose }: { made: OneTimePassword; onClose: () => void }) {
  const [copy, setCopy] = React.useState<"idle" | "done" | "failed">("idle")
  const copyIt = async () => {
    try {
      await navigator.clipboard.writeText(made.one_time_password)
      setCopy("done")
    } catch {
      setCopy("failed")
    }
  }
  return (
    <Dialog open>
      <DialogContent
        showCloseButton={false}
        className={contentClass}
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
      >
        <DialogTitle className="text-base font-bold text-heading">{U.passwordTitle}</DialogTitle>
        <DialogDescription className="leading-7">{U.passwordBody(made.user.display_name, made.valid_days)}</DialogDescription>
        <div dir="ltr" className="flex items-center gap-2 rounded-lg border border-border-strong bg-surface-2 p-2 ps-4">
          <code className="min-w-0 grow font-mono text-lg font-bold tracking-wide select-all">{made.one_time_password}</code>
          <Btn dir="rtl" onClick={copyIt}>
            {copy === "done" ? <Check className="size-4" /> : <Copy className="size-4" />}
            {copy === "done" ? U.copied : U.copy}
          </Btn>
        </div>
        <span role="status" className="sr-only">
          {copy === "done" ? U.copied : ""}
        </span>
        <Alert tone="warn">{copy === "failed" ? U.copyFailed : U.passwordOnce}</Alert>
        <Btn variant="primary" onClick={onClose}>
          {U.done}
        </Btn>
      </DialogContent>
    </Dialog>
  )
}
