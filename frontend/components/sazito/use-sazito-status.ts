"use client"

// writes: opened only from components/sazito/queue.tsx, components/sazito/connection.tsx
import * as React from "react"
import { getSazitoStatus, pullSazito, type SazitoStatus } from "@/lib/api"

const ASK_AGAIN_MS = 2000

/**
 * The connection's state, asked again every two seconds while a read is running. `onRead` is called when a read this screen
 * watched has ended. `status` null: not known yet, or the request failed.
 */
export function useSazitoStatus(onRead?: () => void) {
  const [status, setStatus] = React.useState<SazitoStatus | null>(null)
  const [failed, setFailed] = React.useState(false)
  const [attempt, setAttempt] = React.useState(0)
  const done = React.useEffectEvent(() => onRead?.())
  const running = status?.running === 1

  React.useEffect(() => {
    let cancelled = false
    getSazitoStatus().then(
      (s) => {
        if (cancelled) return
        setStatus(s)
        setFailed(false)
      },
      () => !cancelled && setFailed(true)
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  React.useEffect(() => {
    if (!running) return
    let cancelled = false
    const timer = window.setInterval(() => {
      getSazitoStatus().then(
        (s) => {
          if (cancelled) return
          setStatus(s)
          if (s.running !== 1) done()
        },
        () => undefined // asked again in a moment
      )
    }, ASK_AGAIN_MS)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [running])

  const pull = React.useCallback(async () => {
    const answer = await pullSazito()
    // A read can be over before the first question about it: showing it as running asks once more in any case.
    setStatus({ ...answer, running: 1 })
  }, [])

  return { status, failed, running, refresh: () => setAttempt((a) => a + 1), setStatus, pull }
}
