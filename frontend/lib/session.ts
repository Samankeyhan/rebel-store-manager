/**
 * Who is logged in, for the whole app: the answer of GET /auth/me, kept in memory only (the session itself is a cookie that
 * no script can read). `lib/api.ts` puts the CSRF token on every write, and asks here for a login when the session ended while
 * somebody was typing; the box (components/auth/session-dialog.tsx) registers itself as the one who answers.
 * The server decides what a role may do (api/auth.py); hiding a button is only a courtesy.
 * No React, so `npm test` can run it.
 */

import type { components } from "./api-types.ts"

export type Me = components["schemas"]["MeOut"]
export type Permission = "read" | "write" | "manage_users"

/** `checking` until the first answer; `anonymous.noUsers`: nobody can log in yet, the first «مدیر» has to be made. */
export type SessionState =
  | { status: "checking" }
  | { status: "error" }
  | { status: "anonymous"; noUsers: boolean }
  | { status: "ready"; me: Me }

/** The header every write repeats the token in (api/auth.py). */
export const CSRF_HEADER = "X-CSRF-Token"

/** Which screens a write comes from (api/auth.py SCREENS_VERSION): the server refuses a tab left open over the update that changed units. */
export const SCREENS_HEADER = "X-Screens-Version"
export const SCREENS_VERSION = "2"

const CHECKING: SessionState = { status: "checking" }
let state: SessionState = CHECKING
const listeners = new Set<() => void>()

export const getSession = (): SessionState => state
/** The static export is built without a session. */
export const getServerSession = (): SessionState => CHECKING

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

export function setSession(next: SessionState): void {
  state = next
  for (const listener of [...listeners]) listener()
}

export const currentUser = (): Me | null => (state.status === "ready" ? state.me : null)

export function can(permission: Permission, session: SessionState = state): boolean {
  return session.status === "ready" && session.me.permissions.includes(permission)
}

/** A write the server would refuse anyway: everything but the user's own account, for a role that only reads. */
export function writeIsForbidden(path: string): boolean {
  return state.status === "ready" && !can("write") && !path.startsWith("/auth/")
}

export function csrfHeaders(): Record<string, string> {
  const me = currentUser()
  return { [SCREENS_HEADER]: SCREENS_VERSION, ...(me ? { [CSRF_HEADER]: me.csrf_token } : {}) }
}

// --- a session that ended while the app is open ---

/** Resolves true when the SAME user is logged in again: the call that was refused may be sent once more. */
type Asker = () => Promise<boolean>
let asker: Asker | null = null
let asking: Promise<boolean> | null = null

export function setLoginAsker(next: Asker): () => void {
  asker = next
  return () => {
    if (asker === next) asker = null
  }
}

/** One box for all the calls that fail together. With nobody to ask, the answer is no. */
export function askForLogin(): Promise<boolean> {
  if (!asker) return Promise.resolve(false)
  asking ??= asker().finally(() => {
    asking = null
  })
  return asking
}

// --- where to go after the login ---

const BASE = "http://app.invalid"

/** The page to open after the login, from `?next=`: a page of this app, or the dashboard for anything else. */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/")) return "/"
  let url: URL
  try {
    url = new URL(raw, BASE)
  } catch {
    return "/"
  }
  if (url.origin !== BASE || url.pathname.startsWith("//") || /^\/login\/?$/.test(url.pathname)) return "/"
  return url.pathname + url.search
}

export function loginHref(from: string): string {
  const next = safeNext(from)
  return next === "/" ? "/login/" : `/login/?next=${encodeURIComponent(next)}`
}
