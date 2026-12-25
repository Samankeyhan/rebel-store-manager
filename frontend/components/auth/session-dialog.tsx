"use client"

import * as React from "react"
import { Btn } from "@/components/record-sale/primitives"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import type { Me } from "@/lib/api"
import { currentUser, loginHref, setLoginAsker } from "@/lib/session"
import { A } from "./copy"
import { LoginForm } from "./login-form"

/**
 * The session ended while a page is open: the login over the page, so a half-entered sale stays. The same user goes on where
 * they were (the refused call is sent again); for another user the page starts from the beginning. Mounted once, in the shell.
 */
export function SessionDialog() {
  const [ask, setAsk] = React.useState<{ user: Me["user"]; answer: (again: boolean) => void } | null>(null)

  React.useEffect(
    () =>
      setLoginAsker(
        () =>
          new Promise((answer) => {
            const me = currentUser()
            if (me) setAsk({ user: me.user, answer })
            else answer(false)
          })
      ),
    []
  )

  if (!ask) return null
  return (
    <Dialog open>
      <DialogContent
        showCloseButton={false}
        className="sm:max-w-[400px]"
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
      >
        <DialogTitle className="text-base font-bold text-heading">{A.endedTitle}</DialogTitle>
        <DialogDescription className="leading-6">{A.endedBody}</DialogDescription>
        <LoginForm
          username={ask.user.username}
          onDone={(me) => {
            if (me.user.id !== ask.user.id) {
              window.location.reload()
              return
            }
            setAsk(null)
            ask.answer(true)
          }}
        />
        <Btn
          variant="link"
          className="self-center justify-self-center text-[13px]"
          onClick={() => window.location.assign(loginHref(window.location.pathname + window.location.search))}
        >
          {A.toLogin}
        </Btn>
      </DialogContent>
    </Dialog>
  )
}
