"use client"

import * as React from "react"
import { useRouter } from "next/navigation"
import { RotateCw } from "lucide-react"
import { Btn } from "@/components/record-sale/primitives"
import { loadSession } from "@/lib/api"
import { safeNext } from "@/lib/session"
import { useSession } from "@/lib/use-session"
import { Centered, Splash } from "./centered"
import { A } from "./copy"
import { LoginForm } from "./login-form"

/** «ورود». Somebody who is already logged in goes straight to the page they asked for. */
export function LoginPage() {
  const router = useRouter()
  const session = useSession()
  const [noUsers, setNoUsers] = React.useState(false)
  const ready = session.status === "ready"

  React.useEffect(() => {
    if (ready) router.replace(safeNext(new URLSearchParams(window.location.search).get("next")))
  }, [ready, router])

  if (ready || session.status === "checking") return <Splash label={A.loading} />

  if (noUsers || (session.status === "anonymous" && session.noUsers))
    return (
      <Centered title={A.noUsersTitle}>
        <p className="text-sm leading-7 text-text-2">{A.noUsersBody}</p>
        <code dir="ltr" className="rounded-lg border border-border bg-surface-2 px-3 py-2.5 text-center font-mono text-sm">
          {A.noUsersFile}
        </code>
        <Btn
          size="lg"
          onClick={() => {
            setNoUsers(false)
            void loadSession()
          }}
        >
          <RotateCw className="size-4" />
          {A.refresh}
        </Btn>
      </Centered>
    )

  return (
    <Centered title={A.title}>
      <LoginForm onDone={() => {}} onNoUsers={() => setNoUsers(true)} />
      <p className="text-center text-xs leading-[1.9] text-text-3">{A.forgot}</p>
    </Centered>
  )
}
