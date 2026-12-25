"use client"

import * as React from "react"
import { Eye, EyeOff } from "lucide-react"
import { FieldError, textInputClass } from "@/components/products/drawer-shell"
import { Label } from "@/components/record-sale/primitives"
import { cn } from "@/lib/utils"
import { A } from "./copy"

type InputProps = Omit<React.ComponentProps<"input">, "onChange" | "value" | "id"> & {
  id: string
  label: string
  value: string
  onValue: (value: string) => void
  error?: string | null
  help?: string
  optional?: boolean
  after?: React.ReactNode
}

/** A labelled Latin input (username, password, mobile): left-to-right text in the right-to-left form. 16px on a phone, so iOS does not zoom. */
export function LtrField({ id, label, value, onValue, error, help, optional, after, className, ...props }: InputProps) {
  const note = error || help ? `${id}-note` : undefined
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id} optional={optional}>
        {label}
      </Label>
      <div className="relative flex items-center" dir="ltr">
        <input
          id={id}
          value={value}
          onChange={(e) => onValue(e.target.value)}
          aria-invalid={!!error || undefined}
          aria-describedby={note}
          className={cn(textInputClass(true, !!error), "text-base tabular-nums md:text-sm", after && "pe-11", className)}
          {...props}
        />
        {after}
      </div>
      {error ? (
        <span id={note}>
          <FieldError>{error}</FieldError>
        </span>
      ) : (
        help && (
          <span id={note} className="text-xs leading-[19px] text-text-3">
            {help}
          </span>
        )
      )}
    </div>
  )
}

export function PasswordField(props: Omit<InputProps, "after" | "type">) {
  const [shown, setShown] = React.useState(false)
  const Icon = shown ? EyeOff : Eye
  return (
    <LtrField
      {...props}
      type={shown ? "text" : "password"}
      autoCapitalize="none"
      spellCheck={false}
      after={
        <button
          type="button"
          aria-label={shown ? A.hide : A.show}
          aria-pressed={shown}
          onClick={() => setShown((s) => !s)}
          className="absolute end-1 flex size-9 cursor-pointer items-center justify-center rounded-md text-text-3 outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/30"
        >
          <Icon className="size-[18px]" />
        </button>
      }
    />
  )
}
