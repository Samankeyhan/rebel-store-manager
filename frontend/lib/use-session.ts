"use client"

import * as React from "react"
import { can, getServerSession, getSession, subscribeSession, type Me, type Permission, type SessionState } from "./session"

export function useSession(): SessionState {
  return React.useSyncExternalStore(subscribeSession, getSession, getServerSession)
}

/** The logged-in user; null before the login. */
export function useMe(): Me | null {
  const session = useSession()
  return session.status === "ready" ? session.me : null
}

export function useCan(permission: Permission): boolean {
  return can(permission, useSession())
}

/** False for «بازدیدکننده»: hide every button that changes something (`npm run check:writes` looks for this). */
export function useCanWrite(): boolean {
  return useCan("write")
}
