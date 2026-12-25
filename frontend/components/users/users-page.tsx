"use client"

import * as React from "react"
import { KeyRound, MoreVertical, Pencil, Plus, UserCheck, Users, UserX } from "lucide-react"
import { roleName } from "@/components/auth/copy"
import { ItemName } from "@/components/common/item-name"
import { ErrorBlock, LoadingBlock, StateShell } from "@/components/common/screen-states"
import { badgeBase } from "@/components/common/status"
import { Toast } from "@/components/common/toast"
import { Btn, cardClass } from "@/components/record-sale/primitives"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { useIsMobile } from "@/hooks/use-mobile"
import { getSettings, listUsers, resetUserPassword, updateUser, type OneTimePassword, type User } from "@/lib/api"
import { formatJalaliDateTime } from "@/lib/jalali"
import { toPersianDigits } from "@/lib/persian-numbers"
import { useCan, useMe } from "@/lib/use-session"
import { cn } from "@/lib/utils"
import { U } from "./copy"
import { ConfirmDialog, OneTimePasswordDialog } from "./dialogs"
import { UserDrawer } from "./user-drawer"

type List = { status: "loading" } | { status: "error" } | { status: "ready"; users: User[] }
type Question = { kind: "reset" | "deactivate" | "activate"; user: User }

function StateBadge({ user }: { user: User }) {
  if (!user.is_active) return <span className={cn(badgeBase, "bg-surface-3 text-text-3")}>{U.inactive}</span>
  if (user.must_change_password) return <span className={cn(badgeBase, "bg-warn-soft text-warn")}>{U.oneTime}</span>
  return <span className={cn(badgeBase, "bg-profit-soft text-profit")}>{U.active}</span>
}

/** «کاربران», for a «مدیر» only (the shell shows a notice to anyone else, the server refuses). */
export function UsersPage() {
  const mobile = useIsMobile()
  const mayManage = useCan("manage_users")
  const me = useMe()
  const [list, setList] = React.useState<List>({ status: "loading" })
  const [timeZone, setTimeZone] = React.useState("Asia/Tehran")
  const [attempt, setAttempt] = React.useState(0)
  const [drawer, setDrawer] = React.useState<{ open: boolean; user: User | null; key: number }>({ open: false, user: null, key: 0 })
  const [question, setQuestion] = React.useState<Question | null>(null)
  const [made, setMade] = React.useState<OneTimePassword | null>(null)
  const [toast, setToast] = React.useState<string | null>(null)
  const closeToast = React.useCallback(() => setToast(null), [])

  React.useEffect(() => {
    let cancelled = false
    listUsers().then(
      (users) => !cancelled && setList({ status: "ready", users }),
      () => !cancelled && setList({ status: "error" })
    )
    getSettings().then(
      (s) => !cancelled && s.timezone && setTimeZone(s.timezone),
      () => {}
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  const reload = () => setAttempt((a) => a + 1)
  const openDrawer = (user: User | null) => setDrawer((d) => ({ open: true, user, key: d.key + 1 }))
  const closeDrawer = () => setDrawer((d) => ({ ...d, open: false }))
  const seen = (u: User) => (u.last_seen_at ? formatJalaliDateTime(u.last_seen_at, timeZone) : U.never)
  const isMe = (u: User) => u.id === me?.user.id

  const ask = async ({ kind, user }: Question) => {
    if (kind === "reset") {
      const answer = await resetUserPassword(user.id)
      setMade(answer)
    } else {
      await updateUser(user.id, { is_active: kind === "activate" ? 1 : 0 })
      setToast(kind === "activate" ? U.activated(user.display_name) : U.deactivated(user.display_name))
    }
    setQuestion(null)
    // After a reset of one's own password this session is over: the list would only ask for the login under the password.
    if (!(kind === "reset" && isMe(user))) reload()
  }

  const menu = (u: User) => (
    <DropdownMenu dir="rtl" modal={false}>
      <DropdownMenuTrigger asChild>
        <Btn variant="ghost" size="sm" className={cn("px-0", mobile ? "size-10" : "size-8")} aria-label={`${U.actions} — ${u.display_name}`}>
          <MoreVertical className="size-4" />
        </Btn>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-44">
        <DropdownMenuItem onSelect={() => openDrawer(u)}>
          <Pencil className="size-4" />
          {U.edit}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setQuestion({ kind: "reset", user: u })}>
          <KeyRound className="size-4" />
          {U.reset}
        </DropdownMenuItem>
        {u.is_active ? (
          <DropdownMenuItem className="text-loss" onSelect={() => setQuestion({ kind: "deactivate", user: u })}>
            <UserX className="size-4" />
            {U.deactivate}
          </DropdownMenuItem>
        ) : (
          <DropdownMenuItem onSelect={() => setQuestion({ kind: "activate", user: u })}>
            <UserCheck className="size-4" />
            {U.activate}
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )

  const you = <span className="ms-2 rounded bg-navy-soft px-1.5 py-0.5 text-[11px] font-semibold text-heading">{U.you}</span>
  const phone = (u: User) =>
    u.mobile ? (
      <span dir="ltr" className="tabular-nums">
        {toPersianDigits(u.mobile)}
      </span>
    ) : (
      <span className="text-text-3">—</span>
    )

  let body: React.ReactNode
  if (list.status === "error")
    body = (
      <ErrorBlock
        title={U.errorTitle}
        body={U.errorBody}
        retry={U.retry}
        onRetry={() => {
          setList({ status: "loading" })
          reload()
        }}
        mobile={mobile}
      />
    )
  else if (list.status === "loading") body = <LoadingBlock mobile={mobile} label={U.loadingAria} />
  else if (list.users.length === 0) body = <StateShell icon={Users} mobile={mobile} title={U.emptyTitle} />
  else if (mobile)
    body = (
      <ul className="flex flex-col gap-3">
        {list.users.map((u) => (
          <li key={u.id} className={cn(cardClass, "flex items-start gap-2 py-3 ps-3.5 pe-1.5")}>
            <div className="flex min-w-0 grow flex-col gap-1.5">
              <div className="text-sm font-bold">
                <ItemName>{u.display_name}</ItemName>
                {isMe(u) && you}
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-2">
                <span dir="ltr">{u.username}</span>
                <span>{roleName(u.role)}</span>
                {u.mobile && phone(u)}
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-text-3">
                <StateBadge user={u} />
                {u.last_seen_at ? U.seen(seen(u)) : U.never}
              </div>
            </div>
            {mayManage && menu(u)}
          </li>
        ))}
      </ul>
    )
  else
    body = (
      <section className={cn(cardClass, "overflow-hidden")}>
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-[13.5px]">
            <thead>
              <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-3 [&>th]:text-start [&>th]:whitespace-nowrap">
                <th scope="col" className="w-full">
                  {U.colName}
                </th>
                <th scope="col">{U.colUsername}</th>
                <th scope="col">{U.colRole}</th>
                <th scope="col">{U.colMobile}</th>
                <th scope="col">{U.colState}</th>
                <th scope="col">{U.colSeen}</th>
                <th scope="col" className="w-14">
                  <span className="sr-only">{U.actions}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {list.users.map((u) => (
                <tr
                  key={u.id}
                  className={cn(
                    "[&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-3 [&>td]:whitespace-nowrap",
                    !u.is_active && "text-text-3"
                  )}
                >
                  <td className="max-w-0 min-w-[130px] font-bold">
                    <span className="flex items-center">
                      <ItemName truncate>{u.display_name}</ItemName>
                      {isMe(u) && you}
                    </span>
                  </td>
                  <td>
                    <span dir="ltr">{u.username}</span>
                  </td>
                  <td>{roleName(u.role)}</td>
                  <td>{phone(u)}</td>
                  <td>
                    <StateBadge user={u} />
                  </td>
                  <td className="text-text-3 tabular-nums">{seen(u)}</td>
                  <td>{mayManage && menu(u)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )

  const q = question
  return (
    <div className={cn("flex flex-col", mobile ? "gap-3 pb-24" : "gap-5")}>
      {mayManage && !mobile && (
        <Btn variant="primary" className="self-end" onClick={() => openDrawer(null)}>
          <Plus className="size-4" />
          {U.add}
        </Btn>
      )}
      {body}
      {mayManage && mobile && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-card px-4 pt-3 pb-5">
          <Btn variant="primary" size="lg" className="w-full" onClick={() => openDrawer(null)}>
            <Plus className="size-[18px]" />
            {U.add}
          </Btn>
        </div>
      )}
      <UserDrawer
        key={drawer.key}
        open={drawer.open}
        user={drawer.user}
        mobile={mobile}
        onClose={closeDrawer}
        onCreated={(answer) => {
          closeDrawer()
          setMade(answer)
          reload()
        }}
        onSaved={(user) => {
          closeDrawer()
          setToast(U.updated(user.display_name))
          reload()
        }}
      />
      {q && (
        <ConfirmDialog
          key={`${q.kind}-${q.user.id}`}
          title={q.kind === "reset" ? U.resetTitle : q.kind === "activate" ? U.activateTitle : U.deactivateTitle}
          body={(q.kind === "reset" ? U.resetBody : q.kind === "activate" ? U.activateBody : U.deactivateBody)(q.user.display_name)}
          warning={q.kind === "reset" && isMe(q.user) ? U.resetSelf : undefined}
          confirm={q.kind === "reset" ? U.reset : q.kind === "activate" ? U.activate : U.deactivate}
          run={() => ask(q)}
          onClose={() => setQuestion(null)}
        />
      )}
      {made && <OneTimePasswordDialog made={made} onClose={() => setMade(null)} />}
      {toast && <Toast title={toast} onClose={closeToast} closeLabel={U.close} />}
    </div>
  )
}
