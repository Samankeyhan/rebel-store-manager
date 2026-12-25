"use client"

import * as React from "react"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { Eye } from "lucide-react"
import { AppSidebar } from "@/components/app-sidebar"
import { ErrorBlock, StateShell } from "@/components/common/screen-states"
import { TakeWaitingDialog } from "@/components/common/take-waiting-dialog"
import { CurrencyProvider } from "@/components/currency-provider"
import { btnClass } from "@/components/record-sale/primitives"
import { TopBar } from "@/components/top-bar"
import { TopBarCrumbProvider } from "@/components/top-bar-crumb"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { useIsMobile } from "@/hooks/use-mobile"
import { loadSession, logout } from "@/lib/api"
import { screenNeeds } from "@/lib/nav"
import { can, loginHref } from "@/lib/session"
import { useSession } from "@/lib/use-session"
import { Btn } from "@/components/record-sale/primitives"
import { Centered, Splash } from "./centered"
import { A } from "./copy"
import { PasswordForm } from "./password-form"
import { SessionDialog } from "./session-dialog"

const isLogin = (pathname: string) => /^\/login\/?$/.test(pathname)

/**
 * What stands between the browser and the screens: nothing of the app is drawn (and nothing is fetched) before the server has
 * said who is logged in. No session → /login; a one-time password → «تغییر رمز» and nothing else; a screen the role may not
 * use → a notice. The server refuses all of this by itself (api/auth.py); this is what it looks like.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const router = useRouter()
  const session = useSession()
  const mobile = useIsMobile()
  const login = isLogin(pathname)
  const anonymous = session.status === "anonymous"

  React.useEffect(() => {
    void loadSession()
  }, [])
  React.useEffect(() => {
    if (anonymous && !login) router.replace(loginHref(window.location.pathname + window.location.search))
  }, [anonymous, login, router])

  if (login) return <>{children}</>
  if (session.status === "error")
    return (
      <main className="flex min-h-dvh flex-col justify-center bg-surface-2 p-4">
        <ErrorBlock title={A.errorTitle} body={A.errorBody} retry={A.retry} onRetry={() => void loadSession()} mobile={mobile} />
      </main>
    )
  if (session.status !== "ready") return <Splash label={A.loading} />
  if (session.me.user.must_change_password)
    return (
      <Centered title={A.forcedTitle}>
        <p className="text-sm leading-7 text-text-2">{A.forcedBody}</p>
        <PasswordForm oneTime onDone={() => {}} />
        <Btn variant="link" className="self-center text-[13px]" onClick={() => void logout().catch(() => {})}>
          {A.logout}
        </Btn>
      </Centered>
    )

  const needs = screenNeeds(pathname)
  return (
    <CurrencyProvider>
      <TopBarCrumbProvider>
        <SidebarProvider>
          <AppSidebar />
          <SidebarInset>
            <TopBar />
            <main className="flex-1 p-4 md:p-6">{needs && !can(needs, session) ? <NotForYou needs={needs} mobile={mobile} /> : children}</main>
          </SidebarInset>
        </SidebarProvider>
        <TakeWaitingDialog />
        <SessionDialog />
      </TopBarCrumbProvider>
    </CurrencyProvider>
  )
}

function NotForYou({ needs, mobile }: { needs: string; mobile: boolean }) {
  const managers = needs === "manage_users"
  return (
    <StateShell
      icon={Eye}
      mobile={mobile}
      title={managers ? A.managersTitle : A.readOnlyTitle}
      body={managers ? A.managersBody : A.readOnlyBody}
      action={
        <Link href="/" className={btnClass("outline", mobile ? "lg" : "md", "mt-1.5")}>
          {A.toDashboard}
        </Link>
      }
    />
  )
}
