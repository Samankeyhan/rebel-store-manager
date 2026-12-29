"use client"

import * as React from "react"
import Link from "next/link"
import { Btn, Alert, Help, cardClass } from "@/components/record-sale/primitives"
import {
  listDiscountReasons,
  listPaymentMethods,
  listProducts,
  listSazitoCodes,
  listSazitoPaymentTypes,
  listSazitoVariants,
  type DiscountReason,
  type PaymentMethod,
  type Product,
  type SazitoCode,
  type SazitoPaymentType,
  type SazitoVariant,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import { Connection } from "./connection"
import { C, Q } from "./copy"
import { Discounts, Payments, Products } from "./mappings"
import { useSazitoStatus } from "./use-sazito-status"

type Data = {
  variants: SazitoVariant[]
  codes: SazitoCode[]
  types: SazitoPaymentType[]
  products: Product[]
  methods: PaymentMethod[]
  reasons: DiscountReason[]
}

/**
 * «سازیتو» in the settings (accounting-rules section 29): the connection, and what Sazito's products, codes and gateways are in the
 * app. Every choice here saves by itself, apart from the page's draft. It holds for orders confirmed from now on.
 */
export function SazitoCard({ timeZone, mobile, onToast }: { timeZone: string; mobile: boolean; onToast: (message: string) => void }) {
  const [data, setData] = React.useState<Data | "loading" | "error">("loading")
  const [attempt, setAttempt] = React.useState(0)
  const reload = React.useCallback(() => setAttempt((a) => a + 1), [])
  // A read can bring products, codes and gateways never seen before.
  const sazito = useSazitoStatus(reload)
  const { status, failed, setStatus, refresh } = sazito

  React.useEffect(() => {
    let cancelled = false
    Promise.all([
      listSazitoVariants(),
      listSazitoCodes(),
      listSazitoPaymentTypes(),
      listProducts(true),
      listPaymentMethods(true),
      listDiscountReasons(true),
    ]).then(
      ([variants, codes, types, products, methods, reasons]) =>
        !cancelled && setData({ variants, codes, types, products, methods, reasons }),
      () => !cancelled && setData("error")
    )
    return () => {
      cancelled = true
    }
  }, [attempt])

  const put = (patch: Partial<Data>, message: string) => {
    setData((d) => (typeof d === "string" ? d : { ...d, ...patch }))
    onToast(message)
  }

  const pad = mobile ? "px-3.5" : "px-5"
  let body: React.ReactNode
  if (data === "error" || (failed && !status)) {
    body = (
      <div className={cn(pad, "py-4")}>
        <Alert
          tone="err"
          action={
            <Btn
              size="sm"
              onClick={() => {
                setData("loading")
                reload()
                refresh()
              }}
            >
              {Q.retry}
            </Btn>
          }
        >
          {C.error}
        </Alert>
      </div>
    )
  } else if (data === "loading" || !status) {
    body = <p className={cn(pad, "py-4 text-[13px] text-text-3")}>{C.loading}</p>
  } else {
    body = (
      <>
        <Part title={C.connection} pad={pad}>
          <Connection sazito={{ ...sazito, status }} timeZone={timeZone} mobile={mobile} onToast={onToast} />
        </Part>
        <Part title={C.products} help={C.productsHelp} pad={pad}>
          <Products variants={data.variants} products={data.products} mobile={mobile} onSaved={(variants, message) => put({ variants }, message)} />
        </Part>
        <Part title={C.discounts} help={C.discountsHelp} pad={pad}>
          <Discounts
            codes={data.codes}
            reasons={data.reasons}
            status={status}
            mobile={mobile}
            onCodes={(codes) => put({ codes }, C.saved)}
            onStatus={(s) => {
              setStatus(s)
              onToast(C.saved)
            }}
          />
        </Part>
        <Part title={C.payments} help={C.paymentsHelp} pad={pad}>
          <Payments types={data.types} methods={data.methods} mobile={mobile} onTypes={(types) => put({ types }, C.saved)} />
        </Part>
      </>
    )
  }

  return (
    <section id="sazito" aria-labelledby="st-sazito" className={cn(cardClass, "scroll-mt-20 overflow-hidden")}>
      <div className={cn("flex flex-wrap items-center justify-between gap-3 border-b border-border", pad, mobile ? "py-3" : "py-4")}>
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 id="st-sazito" className={cn("font-bold text-heading", mobile ? "text-sm" : "text-base leading-[26px]")}>
            {C.title}
          </h2>
          <span className="text-xs text-text-3">{C.caption}</span>
        </div>
        <Link href="/orders/?tab=sazito" className="text-xs font-bold text-heading underline underline-offset-4">
          {C.toQueue}
        </Link>
      </div>
      {body}
    </section>
  )
}

function Part({ title, help, pad, children }: { title: string; help?: string; pad: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className={cn("flex flex-col gap-3 border-b border-border py-4 last:border-b-0", pad)}>
      <div className="flex flex-col gap-0.5">
        <h3 className="text-sm font-bold text-heading">{title}</h3>
        {help && <Help>{help}</Help>}
      </div>
      {children}
    </section>
  )
}
