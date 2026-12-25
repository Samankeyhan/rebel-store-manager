"use client"

import * as React from "react"
import { Plus, Tag, Trash2 } from "lucide-react"
import { cn } from "@/lib/utils"
import { DiscountReasonField } from "@/components/common/discount-reason"
import { Money } from "@/components/common/money"
import type { DiscountReason } from "@/lib/api"
import { lineDefaultFill, type OrderDiscountForm } from "@/lib/order-discount"
import { T, type Channel } from "./copy"
import type { LineView } from "./derive"
import { moneyProps } from "./money-field"
import { Btn, Help, InlineMessage, Lockable, MoneyInput, SectionCard, Stepper, cardClass } from "./primitives"
import { OrderDiscountBlock } from "./order-discount-block"
import { ProductPicker } from "./product-picker"
import { discountField, priceField, type Action, type MoneyField, type Product } from "./state"

type ItemsProps = {
  lines: LineView[]
  products: Product[]
  channel: Channel
  itemsNet: number
  orderDiscount: OrderDiscountForm
  orderDiscountAmount: number
  orderDiscountError: string | null
  /** The preset discount reasons, inactive ones included; null = the list could not be loaded. */
  reasons: DiscountReason[] | null
  /** Money fields whose typed amount isn't exact (see state.ts MoneyField). */
  invalidMoney: MoneyField[]
  dispatch: React.Dispatch<Action>
  onAddLine: () => void
  openPicker: number | null
  setOpenPicker: (key: number | null) => void
  mobile: boolean
  /** «ویرایش سفارش»: an order has one line per product, so a product already on another line is not offered. */
  editing?: boolean
  /** «ویرایش سفارش»: the order cannot take line changes now (its status or a settlement): the lines are read-only. */
  pricesLocked?: boolean
}

/** The products a line's picker offers: in an edit, not those already on another line. */
function pickable(props: ItemsProps, key: number): Product[] {
  if (!props.editing) return props.products
  const taken = new Set(props.lines.filter((v) => v.line.key !== key && v.line.productId != null).map((v) => v.line.productId))
  return props.products.filter((p) => !taken.has(p.id))
}

function LineMessages({ view, dispatch }: { view: LineView; dispatch: React.Dispatch<Action> }) {
  return (
    <>
      {view.messages.map((m, i) => (
        <InlineMessage key={i} severity={m.severity} icon={m.icon}>
          <span>{m.text}</span>
          {m.useMax !== undefined && (
            <button
              type="button"
              className="cursor-pointer text-xs font-bold text-heading hover:text-primary"
              onClick={() => dispatch({ type: "line", key: view.line.key, patch: { qty: m.useMax } })}
            >
              {T.v2UseMax(m.useMax)}
            </button>
          )}
          {m.toDraft && (
            <button
              type="button"
              className="cursor-pointer text-xs font-bold text-heading hover:text-primary"
              onClick={() => dispatch({ type: "status", status: "DRAFT" })}
            >
              {T.saveAsDraft}
            </button>
          )}
        </InlineMessage>
      ))}
    </>
  )
}

function DiscountFields({
  view,
  invalid,
  reasons,
  dispatch,
  mobile,
}: {
  view: LineView
  invalid: { invalidMoney: MoneyField[] }
  reasons: DiscountReason[] | null
  dispatch: React.Dispatch<Action>
  mobile: boolean
}) {
  const { line } = view
  const key = line.key
  const max = Math.max(view.gross, 0)
  /** The maximum an entry was just lowered to (the line's total then); null = the last entry was within it. */
  const [cappedAt, setCappedAt] = React.useState<number | null>(null)
  const amount = (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={`disc-${key}`} className="text-xs font-semibold">
        {T.discountAmount}
      </label>
      <MoneyInput
        id={`disc-${key}`}
        {...moneyProps(invalid, dispatch, discountField(key), line.discount, (n) => dispatch({ type: "line", key, patch: { discount: n } }))}
        maxRial={max}
        onCapped={(capped) => setCappedAt(capped ? max : null)}
        tone={view.discountError ? "error" : null}
        className={mobile ? "h-11" : "h-9"}
      />
      {!view.discountError && cappedAt === max && (
        <InlineMessage severity="warn">
          <span className="min-w-0 flex-1">{T.maxDiscount(max)}</span>
        </InlineMessage>
      )}
    </div>
  )
  const reason = (
    <DiscountReasonField
      id={`reason-${key}`}
      reasons={reasons}
      value={{ reasonId: line.discountReasonId, reason: line.discountReason }}
      onChange={(c) => {
        const preset = c.reasonId != null ? reasons?.find((r) => r.id === c.reasonId)?.default_discount : null
        const fill = lineDefaultFill(preset, max)
        if (fill.discount !== undefined) setCappedAt(fill.discount !== preset?.amount ? max : null)
        dispatch({ type: "line", key, patch: { discountReasonId: c.reasonId, discountReason: c.reason, ...fill } })
      }}
      className={mobile ? "h-11" : "h-9"}
    />
  )
  if (mobile) {
    return (
      <div className="flex flex-col gap-2 rounded-lg bg-surface-2 p-2.5">
        {amount}
        {reason}
      </div>
    )
  }
  return (
    <div className="grid grid-cols-[170px_minmax(0,1fr)_auto] items-start gap-2.5 rounded-lg bg-surface-2 p-2.5">
      {amount}
      {reason}
      <Btn variant="ghost" size="sm" className="mt-6" onClick={() => clearDiscount(dispatch, key)}>
        {T.removeDiscount}
      </Btn>
    </div>
  )
}

function clearDiscount(dispatch: React.Dispatch<Action>, key: number) {
  dispatch({ type: "line", key, patch: { discountOpen: false, discount: 0, discountReasonId: null, discountReason: "" } })
}

function AddDiscountButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex cursor-pointer items-center gap-1.5 self-start rounded text-[12.5px] font-semibold text-heading outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/30"
    >
      <Tag className="size-3.5" aria-hidden />
      {T.addDiscount}
    </button>
  )
}

function DesktopLine({ view, props }: { view: LineView; props: ItemsProps }) {
  const { dispatch } = props
  const { line, product } = view
  const key = line.key
  const priceNote = !product
    ? ""
    : line.priceEdited
      ? T.priceManual(view.defaultPrice)
      : props.channel === "WHOLESALE"
        ? T.priceWholesale
        : T.priceRetail
  return (
    <div className="flex flex-col gap-2 border-b border-border py-3">
      <div className="grid grid-cols-[minmax(0,1fr)_104px_144px_110px_36px] items-start gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <ProductPicker
            view={view}
            products={pickable(props, key)}
            channel={props.channel}
            open={props.openPicker === key}
            onOpenChange={(o) => props.setOpenPicker(o ? key : null)}
            onPick={(p) => dispatch({ type: "pickProduct", key, product: p })}
          />
          <Help>{view.meta}</Help>
        </div>
        <Stepper
          value={line.qty}
          onValue={(n) => dispatch({ type: "line", key, patch: { qty: n } })}
          tone={view.qtyTone}
        />
        <div className="flex flex-col gap-1">
          <MoneyInput
            aria-label={T.unitPriceAria}
            {...moneyProps(props, dispatch, priceField(key), line.unitPrice, (n) => dispatch({ type: "price", key, value: n }))}
          />
          <Help className="text-[11.5px]">{priceNote}</Help>
        </div>
        <div className="flex flex-col items-start pt-2 leading-[1.3]">
          <Money value={view.net} className="font-bold" />
          {view.net !== view.gross && <Money value={view.gross} className="text-xs text-text-3 line-through" />}
        </div>
        <Btn
          variant="ghost"
          className="w-9 px-0"
          aria-label={T.removeRow}
          disabled={props.lines.length < 2 && !!props.editing}
          onClick={() => dispatch({ type: "removeLine", key })}
        >
          <Trash2 className="size-4" />
        </Btn>
      </div>
      <LineMessages view={view} dispatch={dispatch} />
      {line.discountOpen ? (
        <DiscountFields view={view} invalid={props} reasons={props.reasons} dispatch={dispatch} mobile={false} />
      ) : (
        <AddDiscountButton onClick={() => dispatch({ type: "line", key, patch: { discountOpen: true } })} />
      )}
    </div>
  )
}

function MobileLine({ view, props }: { view: LineView; props: ItemsProps }) {
  const { dispatch } = props
  const { line } = view
  const key = line.key
  const total = (
    <span className="text-[13px]">
      {T.rowTotalMobile}{" "}
      {view.net !== view.gross && (
        <Money value={view.gross} className="text-xs text-text-3 line-through" />
      )}{" "}
      <b>
        <Money value={view.net} />
      </b>
    </span>
  )
  return (
    <div className="flex flex-col gap-2.5 border-b border-border px-3.5 py-3">
      <div className="flex items-center gap-2">
        <div className="min-w-0 grow">
          <ProductPicker
            view={view}
            products={pickable(props, key)}
            channel={props.channel}
            open={props.openPicker === key}
            onOpenChange={(o) => props.setOpenPicker(o ? key : null)}
            onPick={(p) => dispatch({ type: "pickProduct", key, product: p })}
            mobile
          />
        </div>
        <Btn
          variant="ghost"
          className="size-11 px-0"
          aria-label={T.removeRow}
          disabled={props.lines.length < 2 && !!props.editing}
          onClick={() => dispatch({ type: "removeLine", key })}
        >
          <Trash2 className="size-4" />
        </Btn>
      </div>
      <div className="grid grid-cols-[120px_minmax(0,1fr)] gap-2">
        <Stepper
          size="mobile"
          value={line.qty}
          onValue={(n) => dispatch({ type: "line", key, patch: { qty: n } })}
          tone={view.qtyTone}
        />
        <MoneyInput
          aria-label={T.unitPriceAria}
          {...moneyProps(props, dispatch, priceField(key), line.unitPrice, (n) => dispatch({ type: "price", key, value: n }))}
          className="h-11"
        />
      </div>
      <LineMessages view={view} dispatch={dispatch} />
      {line.discountOpen && <DiscountFields view={view} invalid={props} reasons={props.reasons} dispatch={dispatch} mobile />}
      <div className="flex items-center justify-between">
        {line.discountOpen ? (
          <Btn variant="ghost" size="sm" onClick={() => clearDiscount(dispatch, key)}>
            {T.removeDiscount}
          </Btn>
        ) : (
          <AddDiscountButton onClick={() => dispatch({ type: "line", key, patch: { discountOpen: true } })} />
        )}
        {total}
      </div>
    </div>
  )
}

export function ItemsCard(props: ItemsProps) {
  const { lines, mobile } = props
  const orderDiscount = (
    <OrderDiscountBlock
      form={props.orderDiscount}
      amount={props.orderDiscountAmount}
      itemsNet={props.itemsNet}
      error={props.orderDiscountError}
      invalidMoney={props.invalidMoney}
      reasons={props.reasons}
      dispatch={props.dispatch}
      mobile={mobile}
      locked={!!props.pricesLocked}
    />
  )
  if (mobile) {
    return (
      <section className={cn(cardClass, "flex flex-col")} aria-labelledby="s2">
        <div className="flex justify-between px-3.5 pt-3.5 pb-1">
          <h2 id="s2" className="text-sm font-bold text-heading">
            {T.itemsCard}
          </h2>
          <span className="text-xs text-text-3">{T.rowCount(lines.length)}</span>
        </div>
        {lines.map((v) => (
          <Lockable key={v.line.key} locked={!!props.pricesLocked}>
            <MobileLine view={v} props={props} />
          </Lockable>
        ))}
        <div className="px-3.5 py-3">
          {props.pricesLocked ? (
            <Help>{T.editLinesClosed}</Help>
          ) : (
            <Btn className="h-11 w-full" onClick={props.onAddLine}>
              <Plus className="size-3.5" />
              {T.addProductMobile}
            </Btn>
          )}
        </div>
        <div className="flex flex-col px-3.5 pb-3 empty:hidden">{orderDiscount}</div>
      </section>
    )
  }
  return (
    <SectionCard id="s2" title={T.itemsCard} caption={T.rowCount(lines.length)} bodyClassName="px-5 pt-1 pb-4">
      <div className="grid grid-cols-[minmax(0,1fr)_104px_144px_110px_36px] gap-3 border-b border-border pt-2.5 pb-1.5 text-xs font-bold text-text-3">
        <span>{T.colProduct}</span>
        <span>{T.colQty}</span>
        <span>{T.colUnitPrice}</span>
        <span>{T.colRowTotal}</span>
        <span />
      </div>
      {lines.map((v) => (
        <Lockable key={v.line.key} locked={!!props.pricesLocked}>
          <DesktopLine view={v} props={props} />
        </Lockable>
      ))}
      <div className="flex items-center justify-between gap-3 pt-3">
        {props.pricesLocked ? (
          <Help>{T.editLinesClosed}</Help>
        ) : (
          <Btn size="sm" onClick={props.onAddLine}>
            <Plus className="size-3.5" />
            {T.addRow}
          </Btn>
        )}
        <span className="text-[13px] text-text-3">
          {T.itemsNetFooter}{" "}
          <b className="text-foreground">
            <Money value={props.itemsNet} />
          </b>
        </span>
      </div>
      <div className="mt-3 flex flex-col border-t border-border pt-3 empty:hidden">{orderDiscount}</div>
    </SectionCard>
  )
}
