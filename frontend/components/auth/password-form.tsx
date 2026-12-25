"use client"

import * as React from "react"
import { Loader2 } from "lucide-react"
import { SaveError } from "@/components/products/drawer-shell"
import { Btn } from "@/components/record-sale/primitives"
import { ApiError, changePassword } from "@/lib/api"
import { useMe } from "@/lib/use-session"
import { A } from "./copy"
import { PasswordField } from "./fields"

type Errors = { current?: string; next?: string; repeat?: string }
const MIN_LENGTH = 10 // db/passwords.py; the server decides

/** «تغییر رمز»: the current one, the new one, and the new one again. */
export function PasswordForm({ oneTime = false, onDone }: { oneTime?: boolean; onDone: () => void }) {
  const me = useMe()
  const [current, setCurrent] = React.useState("")
  const [next, setNext] = React.useState("")
  const [repeat, setRepeat] = React.useState("")
  const [errors, setErrors] = React.useState<Errors>({})
  const [failure, setFailure] = React.useState<{ message: string; code: string } | null>(null)
  const [busy, setBusy] = React.useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    const found: Errors = {}
    if (!current) found.current = A.enterCurrent
    if ([...next].length < MIN_LENGTH) found.next = A.tooShort
    else if (next !== repeat) found.repeat = A.notSame
    setErrors(found)
    setFailure(null)
    if (Object.keys(found).length > 0) return
    setBusy(true)
    try {
      await changePassword(current, next)
      setCurrent("")
      setNext("")
      setRepeat("")
      onDone()
    } catch (err) {
      if (err instanceof ApiError && err.field === "current_password") setErrors({ current: err.message })
      else if (err instanceof ApiError && err.field === "new_password") setErrors({ next: err.message })
      else
        setFailure(
          err instanceof ApiError
            ? { message: err.status === 0 ? A.errorTitle : err.message, code: err.status === 0 ? "NET_TIMEOUT" : (err.code ?? `PASSWORD_${err.status}`) }
            : { message: String(err), code: "UNKNOWN" }
        )
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
      {failure && <SaveError {...failure} />}
      {/* For the browser's password manager: whose password this is. */}
      <input type="text" autoComplete="username" value={me?.user.username ?? ""} readOnly hidden />
      <PasswordField
        id="password-current"
        label={oneTime ? A.currentOneTime : A.current}
        value={current}
        onValue={setCurrent}
        error={errors.current}
        autoComplete="current-password"
      />
      <PasswordField
        id="password-next"
        label={A.next}
        value={next}
        onValue={setNext}
        error={errors.next}
        help={A.rule}
        autoComplete="new-password"
      />
      <PasswordField
        id="password-repeat"
        label={A.repeat}
        value={repeat}
        onValue={setRepeat}
        error={errors.repeat}
        autoComplete="new-password"
      />
      <div className="flex flex-wrap items-center gap-3">
        <Btn type="submit" variant="primary" disabled={busy} aria-busy={busy || undefined}>
          {busy && <Loader2 className="size-4 animate-spin" />}
          {A.change}
        </Btn>
        {!oneTime && <span className="text-xs leading-[19px] text-text-3">{A.others}</span>}
      </div>
    </form>
  )
}
