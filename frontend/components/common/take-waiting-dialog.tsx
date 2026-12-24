"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { Btn } from "@/components/record-sale/primitives"
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { formatQuantity } from "@/lib/persian-numbers"
import { setTakeAsker, type TakeChoice, type TakeQuestion } from "@/lib/take-waiting"
import { W } from "./copy"

type Open = TakeQuestion & { answer: (choice: TakeChoice) => void }

/**
 * Asked before stock that orders waiting for materials need is taken (accounting-rules section 25): which orders would be
 * left short, then «ثبت در انتظار متریال» (the default, where the write can wait) or «برداشت از موجودی». Mounted once,
 * in the providers.
 */
export function TakeWaitingDialog() {
  const [open, setOpen] = React.useState<Open | null>(null)
  const preferred = React.useRef<HTMLButtonElement>(null)

  React.useEffect(() => setTakeAsker((question) => new Promise<TakeChoice>((answer) => setOpen({ ...question, answer }))), [])

  const reply = (choice: TakeChoice) => {
    open?.answer(choice)
    setOpen(null)
  }
  const unit = (u: string) => (u === "piece" ? W.piece : u)

  return (
    <Dialog open={open != null} onOpenChange={(next) => !next && reply("cancel")}>
      {open && (
        <DialogContent
          className="max-h-[85dvh] overflow-y-auto sm:max-w-lg"
          onOpenAutoFocus={(e) => {
            e.preventDefault()
            preferred.current?.focus()
          }}
        >
          <DialogTitle className="pe-8 text-base leading-7">{W.title}</DialogTitle>
          <DialogDescription>{W.intro}</DialogDescription>
          <ul className="flex flex-col gap-2 text-[13px]">
            {open.orders.map((o) => (
              <li key={o.order_id} className="rounded-lg border border-border px-3 py-2">
                <b dir="ltr">{o.invoice_number ?? `#${o.order_id}`}</b>
                {o.items.map((i) => (
                  <div key={`${i.item_type}:${i.item_id}`} className="mt-1">
                    <ItemName>{i.item_name}</ItemName>
                    <p className="text-text-3 tabular-nums">
                      {W.row(formatQuantity(i.needed), formatQuantity(i.missing), unit(i.unit))}
                    </p>
                  </div>
                ))}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap justify-end gap-2">
            {open.canWait ? (
              <>
                <Btn onClick={() => reply("take")}>{W.take}</Btn>
                <Btn ref={preferred} variant="primary" onClick={() => reply("wait")}>
                  {W.wait}
                </Btn>
              </>
            ) : (
              <>
                <Btn onClick={() => reply("take")}>{W.take}</Btn>
                <Btn ref={preferred} variant="primary" onClick={() => reply("cancel")}>
                  {W.cancel}
                </Btn>
              </>
            )}
          </div>
        </DialogContent>
      )}
    </Dialog>
  )
}
