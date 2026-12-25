"use client"

// writes: opened only from components/users/users-page.tsx
import * as React from "react"
import { Loader2 } from "lucide-react"
import { roleName } from "@/components/auth/copy"
import { LtrField } from "@/components/auth/fields"
import { DrawerShell, FieldError, SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Btn, Label, OptionTile } from "@/components/record-sale/primitives"
import { ApiError, createUser, updateUser, type OneTimePassword, type User } from "@/lib/api"
import { toPersianDigits } from "@/lib/persian-numbers"
import { U } from "./copy"
import { failureOf, type Failure } from "./failure"

const ROLES = ["VIEWER", "MANAGER"] as const
type Field = "username" | "display_name" | "mobile"

/** Add a user (the one-time password comes back in the answer) or change the name, role and mobile. Re-mount per opening. */
export function UserDrawer({
  open,
  user,
  mobile,
  onClose,
  onCreated,
  onSaved,
}: {
  open: boolean
  /** null = a new user. */
  user: User | null
  mobile: boolean
  onClose: () => void
  onCreated: (made: OneTimePassword) => void
  onSaved: (user: User) => void
}) {
  const [username, setUsername] = React.useState("")
  const [name, setName] = React.useState(user?.display_name ?? "")
  const [role, setRole] = React.useState<string>(user?.role ?? "VIEWER")
  const [phone, setPhone] = React.useState(user?.mobile ? toPersianDigits(user.mobile) : "")
  const [errors, setErrors] = React.useState<Partial<Record<Field, string>>>({})
  const [failure, setFailure] = React.useState<Failure | null>(null)
  const [busy, setBusy] = React.useState(false)

  const submit = async () => {
    if (busy) return
    setFailure(null)
    if (!name.trim()) {
      setErrors({ display_name: U.nameRequired })
      return
    }
    setErrors({})
    setBusy(true)
    const body = { display_name: name.trim(), role, mobile: phone.trim() || null }
    try {
      if (user) onSaved(await updateUser(user.id, body))
      else onCreated(await createUser({ ...body, username: username.trim() }))
    } catch (e) {
      if (e instanceof ApiError && (e.code === "USERNAME_TAKEN" || e.code === "USERNAME_INVALID")) setErrors({ username: e.message })
      else if (e instanceof ApiError && e.code === "MOBILE_INVALID") setErrors({ mobile: e.message })
      else if (e instanceof ApiError && e.field === "display_name") setErrors({ display_name: e.message })
      else setFailure(failureOf(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && onClose()}
      mobile={mobile}
      title={user ? U.titleEdit : U.titleNew}
      busy={busy}
      footer={
        <>
          <Btn variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={submit}>
            {busy && <Loader2 className="size-4 animate-spin" />}
            {user ? U.save : U.create}
          </Btn>
          <Btn disabled={busy} onClick={onClose}>
            {U.cancel}
          </Btn>
        </>
      }
    >
      <form
        className="flex flex-col gap-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        {failure && <SaveError {...failure} />}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="user-name">{U.name}</Label>
          <input
            id="user-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={U.namePlaceholder}
            autoComplete="off"
            maxLength={80}
            aria-invalid={!!errors.display_name || undefined}
            className={textInputClass(mobile, !!errors.display_name)}
          />
          {errors.display_name && <FieldError>{errors.display_name}</FieldError>}
        </div>
        <LtrField
          id="user-username"
          label={U.username}
          value={user ? user.username : username}
          onValue={setUsername}
          disabled={user != null}
          error={errors.username}
          help={user ? U.usernameFixed : U.usernameHelp}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          className="disabled:opacity-60"
        />
        <div className="flex flex-col gap-1.5">
          <Label>{U.role}</Label>
          <div role="radiogroup" aria-label={U.role} className="flex flex-col gap-2">
            {ROLES.map((r) => (
              <OptionTile key={r} selected={role === r} onSelect={() => setRole(r)}>
                <span className="block text-sm font-bold">{roleName(r)}</span>
                <span className="block text-xs leading-[19px] font-normal whitespace-normal text-text-3">{U.roleHelp[r]}</span>
              </OptionTile>
            ))}
          </div>
        </div>
        <LtrField
          id="user-mobile"
          label={U.mobile}
          optional
          type="tel"
          inputMode="tel"
          autoComplete="off"
          value={phone}
          onValue={setPhone}
          error={errors.mobile}
        />
        <button type="submit" hidden />
      </form>
    </DrawerShell>
  )
}
