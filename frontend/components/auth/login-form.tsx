"use client"

import * as React from "react"
import { Loader2 } from "lucide-react"
import { Alert, Btn } from "@/components/record-sale/primitives"
import { ErrorCodeLine } from "@/components/common/error-code-line"
import { ApiError, login, type Me } from "@/lib/api"
import { A } from "./copy"
import { LtrField, PasswordField } from "./fields"

/** Username, password and the refusal: on the login page and in the box over a page whose session ended. */
export function LoginForm({
  username: initial = "",
  onDone,
  onNoUsers,
}: {
  username?: string
  onDone: (me: Me) => void
  onNoUsers?: () => void
}) {
  const [username, setUsername] = React.useState(initial)
  const [password, setPassword] = React.useState("")
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string | null } | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!username.trim() || !password) {
      setError({ message: A.missing, code: null })
      return
    }
    setBusy(true)
    setError(null)
    try {
      onDone(await login(username, password))
    } catch (err) {
      setBusy(false)
      if (err instanceof ApiError && err.code === "NO_USERS_YET") onNoUsers?.()
      if (err instanceof ApiError && err.code === "LOGIN_FAILED") setPassword("")
      setError(
        err instanceof ApiError
          ? { message: err.status === 0 ? A.errorTitle : err.message, code: err.status === 0 ? "NET_TIMEOUT" : (err.code ?? `LOGIN_${err.status}`) }
          : { message: String(err), code: "UNKNOWN" }
      )
    }
  }

  return (
    <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
      {error && (
        <Alert tone="err">
          {error.message}
          <ErrorCodeLine code={error.code} />
        </Alert>
      )}
      <LtrField
        id="login-username"
        label={A.username}
        value={username}
        onValue={setUsername}
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        autoFocus={!initial}
      />
      <PasswordField
        id="login-password"
        label={A.password}
        value={password}
        onValue={setPassword}
        autoComplete="current-password"
        autoFocus={!!initial}
      />
      <Btn type="submit" variant="primary" size="lg" className="mt-1 w-full" disabled={busy} aria-busy={busy || undefined}>
        {busy && <Loader2 className="size-4 animate-spin" />}
        {A.submit}
      </Btn>
    </form>
  )
}
