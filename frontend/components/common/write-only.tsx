"use client"

import * as React from "react"
import { Btn } from "@/components/record-sale/primitives"
import { useCanWrite } from "@/lib/use-session"

/**
 * What only a user who may change things sees: nothing for «بازدیدکننده». The server refuses the call in any case
 * (api/auth.py); this keeps a button that could only fail off the screen. `npm run check:writes` looks for these names.
 */
export function WriteOnly({ children }: { children: React.ReactNode }) {
  return useCanWrite() ? <>{children}</> : null
}

/** A button that changes something, or that opens the form which does. */
export function WriteBtn(props: React.ComponentProps<typeof Btn>) {
  return useCanWrite() ? <Btn {...props} /> : null
}

/** Form fields that stay readable but cannot be changed by a user who may only look. */
export function WriteFields({ children }: { children: React.ReactNode }) {
  return (
    <fieldset disabled={!useCanWrite()} className="contents">
      {children}
    </fieldset>
  )
}
