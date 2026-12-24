"use client"

import * as React from "react"
import { Alert } from "@/components/record-sale/primitives"
import { getIntegrityStatus, type IntegrityStatus } from "@/lib/api"
import { D } from "./copy"

const RETRY_MS = 4000
const MAX_TRIES = 30

/**
 * What the check made after the app started found: the failing parts by name, and a quieter note when it could not finish.
 * Nothing while it runs, when all is well (warnings included) or when the request fails.
 */
export function IntegrityBanner() {
  const [status, setStatus] = React.useState<IntegrityStatus | null>(null)

  React.useEffect(() => {
    let stopped = false
    let timer: number | undefined
    const ask = (tries: number) => {
      getIntegrityStatus().then(
        (s) => {
          if (stopped) return
          if (s.state !== "pending") setStatus(s)
          else if (tries < MAX_TRIES) timer = window.setTimeout(() => ask(tries + 1), RETRY_MS)
        },
        () => {}
      )
    }
    ask(1)
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [])

  if (!status) return null
  const incomplete = status.state === "incomplete" || status.unfinished_checks.length > 0
  return (
    <>
      {status.problem_checks.length > 0 && (
        <Alert tone="err" icon="triangle" title={D.integrityTitle}>
          <span>{D.integrityBody}</span>
          <ul className="list-inside list-disc font-semibold">
            {status.problem_checks.map((key) => (
              <li key={key}>{D.integrityChecks[key] ?? key}</li>
            ))}
          </ul>
        </Alert>
      )}
      {incomplete && (
        <p role="status" className="rounded-[10px] border border-border bg-surface-2 px-4 py-2.5 text-xs text-text-2">
          <b className="text-heading">{D.integrityIncomplete}</b> — {D.integrityIncompleteBody}
        </p>
      )}
    </>
  )
}
