"use client"

import * as React from "react"
import { Check, Loader2 } from "lucide-react"
import { ItemName } from "@/components/common/item-name"
import { ItemPicker } from "@/components/common/item-picker"
import { WriteBtn } from "@/components/common/write-only"
import { Alert, Btn, Help } from "@/components/record-sale/primitives"
import {
  setSazitoCode,
  setSazitoPaymentType,
  setSazitoVariant,
  updateSazitoSettings,
  type DiscountReason,
  type PaymentMethod,
  type Product,
  type SazitoCode,
  type SazitoPaymentType,
  type SazitoStatus,
  type SazitoVariant,
} from "@/lib/api"
import { byNeed, preselected } from "@/lib/sazito"
import { useCanWrite } from "@/lib/use-session"
import { cn } from "@/lib/utils"
import { ChoiceMenu, problemOf, type Option } from "./bits"
import { C, Q } from "./copy"

const NONE = "none"

/** Which product of the app each Sazito product is. Those without one come first, the suggestion already picked. */
export function Products({
  variants,
  products,
  mobile,
  onSaved,
}: {
  variants: SazitoVariant[]
  products: Product[]
  mobile: boolean
  onSaved: (rows: SazitoVariant[], message: string) => void
}) {
  const [open, setOpen] = React.useState(false)
  const items = React.useMemo(() => products.map((p) => ({ id: p.id, name: p.name, sub: p.category_name })), [products])
  if (variants.length === 0) return <p className="text-[13px] text-text-3">{C.productsEmpty}</p>
  const rows = byNeed(variants)
  // An archived product holds an order up as much as a missing one does.
  const left = rows.filter((v) => v.product_id == null || v.product_is_active === 0)
  const mapped = rows.filter((v) => !left.includes(v))
  const row = (v: SazitoVariant) => (
    <ProductRow key={`${v.variant_id}:${v.product_id}`} variant={v} items={items} mobile={mobile} onSaved={onSaved} />
  )
  return (
    <div className="flex flex-col gap-3">
      <p role="status" className={cn("text-[13px] font-semibold", left.length > 0 ? "text-warn" : "text-profit")}>
        {C.productsLeft(left.length)}
      </p>
      {left.length > 0 && <ul className="m-0 flex list-none flex-col gap-2.5 p-0">{left.map(row)}</ul>}
      {mapped.length > 0 && (
        <Btn size="sm" variant="ghost" className={cn("self-start", mobile && "h-11")} aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? C.hideMapped : C.showMapped(mapped.length)}
        </Btn>
      )}
      {open && <ul className="m-0 flex list-none flex-col gap-2.5 p-0">{mapped.map(row)}</ul>}
    </div>
  )
}

function ProductRow({
  variant,
  items,
  mobile,
  onSaved,
}: {
  variant: SazitoVariant
  items: { id: number; name: string; sub: string }[]
  mobile: boolean
  onSaved: (rows: SazitoVariant[], message: string) => void
}) {
  const id = React.useId()
  const canWrite = useCanWrite()
  const [picked, setPicked] = React.useState<number | null>(() => preselected(variant))
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<string | null>(null)
  const isNew = variant.product_id == null

  /** null: the choice is taken back, and the orders with this product wait again. */
  const save = async (productId: number | null) => {
    setBusy(true)
    setProblem(null)
    try {
      const rows = await setSazitoVariant(variant.variant_id, productId)
      onSaved(rows, productId == null ? C.productUnmapped(variant.title) : C.productSaved(variant.title))
    } catch (e) {
      setProblem(problemOf(e, Q.errorBody).message)
      setBusy(false)
    }
  }

  return (
    <li className={cn("flex flex-col gap-2 rounded-[10px] border p-3", isNew ? "border-warn" : "border-border")}>
      <div className={cn("flex gap-3", mobile ? "flex-col" : "items-center")}>
        <label htmlFor={id} className="flex min-w-0 grow basis-0 flex-col gap-0.5">
          <ItemName className="text-sm font-semibold">{variant.title}</ItemName>
          {variant.sku && (
            <span className="text-xs text-text-3">
              <bdi dir="ltr">{variant.sku}</bdi>
            </span>
          )}
        </label>
        <div className="flex min-w-0 grow basis-0 flex-col gap-1">
          <ItemPicker
            id={id}
            items={items}
            value={picked}
            onPick={setPicked}
            placeholder={variant.product_name ?? C.productPick}
            searchLabel={C.productSearch}
            emptyText={C.productNone}
            noMatchText={C.productNoMatch}
            mobile={mobile}
            disabled={busy || !canWrite}
          />
          {isNew && picked != null && picked === variant.suggested_product_id && <Help>{C.suggested}</Help>}
          {variant.product_is_active === 0 && <span className="text-xs font-medium text-loss">{C.productArchived}</span>}
        </div>
        {!isNew && picked === variant.product_id && (
          <WriteBtn variant="ghost" size="sm" className={mobile ? "h-11 self-start" : undefined} disabled={busy} onClick={() => void save(null)}>
            {C.unmap}
          </WriteBtn>
        )}
        {(isNew || picked !== variant.product_id) && (
          <WriteBtn
            variant="primary"
            className={mobile ? "h-12 w-full" : undefined}
            disabled={busy || picked == null}
            aria-busy={busy || undefined}
            onClick={() => void save(picked)}
          >
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
            {isNew ? C.accept : C.save}
          </WriteBtn>
        )}
      </div>
      {problem && <Alert tone="err">{problem}</Alert>}
    </li>
  )
}

/** A row that saves as soon as another option is chosen. */
function ChoiceRow({
  name,
  ltr,
  value,
  current,
  options,
  none,
  warn,
  mobile,
  onChoose,
}: {
  name: string
  ltr?: boolean
  value: number | null
  /** The name of the chosen one, for when it is no longer among the options (made inactive). */
  current: string | null
  options: Option[]
  none: string
  warn?: boolean
  mobile: boolean
  onChoose: (id: number | null) => Promise<void>
}) {
  const id = React.useId()
  const canWrite = useCanWrite()
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<string | null>(null)
  const listed = value == null || options.some((o) => o.value === String(value))
  const all = [
    ...options,
    ...(listed ? [] : [{ value: String(value), name: current ?? C.gone, extra: C.gone }]),
    { value: NONE, name: none },
  ]
  return (
    <li className="flex flex-col gap-2 border-b border-border py-2.5 last:border-b-0">
      <div className={cn("flex gap-x-3 gap-y-1.5", mobile ? "flex-col" : "items-center")}>
        <label htmlFor={id} className="min-w-0 grow basis-0 text-sm font-semibold">
          {ltr ? <bdi dir="ltr">{name}</bdi> : <ItemName>{name}</ItemName>}
        </label>
        <div className="min-w-0 grow basis-0">
          <ChoiceMenu
            id={id}
            label={name}
            value={value == null ? NONE : String(value)}
            options={all}
            placeholder={none}
            missing={warn && value == null}
            disabled={busy || !canWrite}
            mobile={mobile}
            onChange={(v) => {
              const next = v === NONE ? null : Number(v)
              if (next === value) return
              setBusy(true)
              setProblem(null)
              onChoose(next)
                .catch((e: unknown) => setProblem(problemOf(e, Q.errorBody).message))
                .finally(() => setBusy(false))
            }}
          />
        </div>
      </div>
      {problem && <Alert tone="err">{problem}</Alert>}
    </li>
  )
}

/** The reason each code is recorded with, and that of a customer's credit; and what the card offers for a sale price. */
export function Discounts({
  codes,
  reasons,
  status,
  mobile,
  onCodes,
  onStatus,
}: {
  codes: SazitoCode[]
  reasons: DiscountReason[]
  status: SazitoStatus
  mobile: boolean
  onCodes: (rows: SazitoCode[]) => void
  onStatus: (status: SazitoStatus) => void
}) {
  const options = reasons.filter((r) => r.is_active === 1).map((r) => ({ value: String(r.id), name: r.name }))
  const nameOf = (id: number | null) => reasons.find((r) => r.id === id)?.name ?? null
  return (
    <>
      <ul className="m-0 list-none p-0">
        <ChoiceRow
          name={C.credit}
          value={status.credit_reason_id}
          current={nameOf(status.credit_reason_id)}
          options={options}
          none={C.reasonNone}
          warn
          mobile={mobile}
          onChoose={async (id) => onStatus(await updateSazitoSettings({ credit_reason_id: id }))}
        />
        <ChoiceRow
          name={C.sale}
          value={status.sale_suggestion_id}
          current={nameOf(status.sale_suggestion_id)}
          options={options}
          none={C.saleNone}
          mobile={mobile}
          onChoose={async (id) => onStatus(await updateSazitoSettings({ sale_suggestion_id: id }))}
        />
        <li>
          <Help>{C.saleHelp}</Help>
        </li>
        {codes.map((c) => (
          <ChoiceRow
            key={c.code}
            name={c.code}
            ltr
            value={c.reason_id}
            current={c.reason_name}
            options={options}
            none={C.reasonNone}
            warn
            mobile={mobile}
            onChoose={async (id) => onCodes(await setSazitoCode(c.code, id))}
          />
        ))}
      </ul>
      {codes.length === 0 && <p className="text-[13px] text-text-3">{C.codesEmpty}</p>}
    </>
  )
}

/** The payment method each of Sazito's gateways is. */
export function Payments({
  types,
  methods,
  mobile,
  onTypes,
}: {
  types: SazitoPaymentType[]
  methods: PaymentMethod[]
  mobile: boolean
  onTypes: (rows: SazitoPaymentType[]) => void
}) {
  if (types.length === 0) return <p className="text-[13px] text-text-3">{C.paymentsEmpty}</p>
  const options = methods.filter((m) => m.is_active === 1).map((m) => ({ value: String(m.id), name: m.name }))
  return (
    <ul className="m-0 list-none p-0">
      {types.map((t) => (
        <ChoiceRow
          key={t.code}
          name={t.title || Q.gatewayUnnamed}
          value={t.payment_method_id}
          current={t.payment_method_name}
          options={options}
          none={C.reasonNone}
          warn
          mobile={mobile}
          onChoose={async (id) => onTypes(await setSazitoPaymentType(t.code, id))}
        />
      ))}
    </ul>
  )
}
