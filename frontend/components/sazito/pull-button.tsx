"use client"

import * as React from "react"
import { Loader2, RefreshCw } from "lucide-react"
import { WriteBtn } from "@/components/common/write-only"
import { problemOf } from "./bits"
import { Q } from "./copy"

/** «دریافت الآن». What the server answers instead (too soon, not set up) goes to `onProblem`. */
export function PullButton({
  running,
  pull,
  onProblem,
  className,
}: {
  running: boolean
  pull: () => Promise<void>
  onProblem: (message: string | null) => void
  className?: string
}) {
  const [asking, setAsking] = React.useState(false)
  const busy = running || asking
  return (
    <WriteBtn
      size="sm"
      className={className}
      disabled={busy}
      aria-busy={busy || undefined}
      onClick={() => {
        setAsking(true)
        onProblem(null)
        pull()
          .catch((e: unknown) => onProblem(problemOf(e, Q.pullFailed).message))
          .finally(() => setAsking(false))
      }}
    >
      {busy ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
      {busy ? Q.pulling : Q.pull}
    </WriteBtn>
  )
}
