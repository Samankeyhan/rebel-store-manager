"use client"

import { RotateCw } from "lucide-react"
import { ErrorCodeLine } from "@/components/common/error-code-line"
import { Alert, Btn } from "@/components/record-sale/primitives"
import { classifyPreviewError } from "@/lib/preview-error"
import { M } from "./copy"

/**
 * A preview that could not be read, with the real reason and «تلاش دوباره». `fallback` is the screen's own sentence for
 * an unexpected failure.
 */
export function PreviewError({ error, fallback, onRetry }: { error: unknown; fallback?: string; onRetry: () => void }) {
  const failure = classifyPreviewError(error)
  const text =
    failure.kind === "network" ? M.previewNoConnection : failure.kind === "refusal" ? failure.message : (fallback ?? M.previewFailed)
  return (
    <Alert
      tone="err"
      action={
        <Btn size="sm" className="shrink-0" onClick={onRetry}>
          <RotateCw className="size-3.5" aria-hidden />
          {M.previewRetry}
        </Btn>
      }
    >
      {text}
      {failure.kind === "unexpected" && <ErrorCodeLine code={failure.code} />}
    </Alert>
  )
}
