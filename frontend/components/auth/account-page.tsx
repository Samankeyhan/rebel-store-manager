"use client"

import * as React from "react"
import { KeyRound, Loader2, UserRound } from "lucide-react"
import { ItemName } from "@/components/common/item-name"
import { Toast } from "@/components/common/toast"
import { SaveError } from "@/components/products/drawer-shell"
import { Btn, SectionCard } from "@/components/record-sale/primitives"
import { ApiError, updateMyMobile } from "@/lib/api"
import { toPersianDigits } from "@/lib/persian-numbers"
import { useMe } from "@/lib/use-session"
import { A, roleName } from "./copy"
import { LtrField } from "./fields"
import { PasswordForm } from "./password-form"

/** «حساب من»: who is logged in, their own mobile number, and «تغییر رمز». Every role has it. */
export function AccountPage() {
  const me = useMe()
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])
  if (!me) return null
  const facts: [string, React.ReactNode][] = [
    [A.name, <ItemName key="n">{me.user.display_name}</ItemName>],
    [A.username, <span key="u" dir="ltr">{me.user.username}</span>],
    [A.role, roleName(me.user.role)],
  ]
  return (
    <div className="flex max-w-[560px] flex-col gap-5">
      <SectionCard id="account" title={A.accountTitle} icon={<UserRound className="size-[18px]" aria-hidden />} bodyClassName="flex flex-col gap-5">
        <dl className="flex flex-col gap-2.5 text-sm">
          {facts.map(([label, value]) => (
            <div key={label} className="flex gap-3">
              <dt className="w-24 shrink-0 text-text-3">{label}</dt>
              <dd className="min-w-0 font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
        <MobileForm key={me.user.mobile ?? ""} mobile={me.user.mobile} onSaved={setToast} />
      </SectionCard>
      <SectionCard id="password" title={A.passwordTitle} icon={<KeyRound className="size-[18px]" aria-hidden />}>
        <PasswordForm onDone={() => setToast(A.changed)} />
      </SectionCard>
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={A.close} />}
    </div>
  )
}

function MobileForm({ mobile, onSaved }: { mobile: string | null; onSaved: (message: string) => void }) {
  const saved = mobile ? toPersianDigits(mobile) : ""
  const [value, setValue] = React.useState(saved)
  const [error, setError] = React.useState<string | null>(null)
  const [failure, setFailure] = React.useState<{ message: string; code: string } | null>(null)
  const [busy, setBusy] = React.useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    setError(null)
    setFailure(null)
    setBusy(true)
    try {
      const me = await updateMyMobile(value.trim() || null)
      onSaved(me.user.mobile ? A.mobileSaved : A.mobileCleared)
    } catch (err) {
      if (err instanceof ApiError && err.code === "MOBILE_INVALID") setError(err.message)
      else
        setFailure(
          err instanceof ApiError
            ? { message: err.status === 0 ? A.errorTitle : err.message, code: err.status === 0 ? "NET_TIMEOUT" : (err.code ?? `ACCOUNT_${err.status}`) }
            : { message: String(err), code: "UNKNOWN" }
        )
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="flex flex-col gap-3 border-t border-border pt-5" onSubmit={submit} noValidate>
      {failure && <SaveError {...failure} />}
      <LtrField
        id="account-mobile"
        label={A.mobile}
        optional
        type="tel"
        inputMode="tel"
        autoComplete="tel"
        placeholder={A.mobilePlaceholder}
        value={value}
        onValue={setValue}
        error={error}
        help={A.mobileHelp}
      />
      <Btn type="submit" className="self-start" disabled={busy || value.trim() === saved} aria-busy={busy || undefined}>
        {busy && <Loader2 className="size-4 animate-spin" />}
        {A.save}
      </Btn>
    </form>
  )
}
