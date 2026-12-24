/**
 * Why a preview request failed, for the shared error block (components/common/preview-error.tsx): the backend could
 * not be reached, it refused for a known reason (its Persian text is already on the error), or something unexpected,
 * named by a code the owner can read out. Dependency-free so `node --test` can run it (preview-error.test.mjs).
 */

import { showsErrorCode } from "./error-codes.ts"

export type PreviewFailure =
  | { kind: "network" }
  | { kind: "refusal"; message: string }
  | { kind: "unexpected"; code: string }

/** `error` is what a preview call threw (lib/api.ts ApiError: status 0 = the backend was not reached). */
export function classifyPreviewError(error: unknown): PreviewFailure {
  const e = error as { status?: unknown; code?: unknown; message?: unknown } | null | undefined
  if (typeof e?.status !== "number") return { kind: "unexpected", code: "UNKNOWN" }
  if (e.status === 0) return { kind: "network" }
  const code = typeof e.code === "string" ? e.code : null
  if (code && !showsErrorCode(code) && typeof e.message === "string") return { kind: "refusal", message: e.message }
  return { kind: "unexpected", code: code ?? `HTTP_${e.status}` }
}
