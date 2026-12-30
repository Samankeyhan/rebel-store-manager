"use client"

import * as React from "react"
import Link from "next/link"
import { Check, CircleAlert, Link2, Loader2 } from "lucide-react"
import { ErrorCodeLine } from "@/components/common/error-code-line"
import { ItemName } from "@/components/common/item-name"
import { Money } from "@/components/common/money"
import { badgeBase } from "@/components/common/status"
import { WriteBtn } from "@/components/common/write-only"
import { Alert, Help, Label, cardClass } from "@/components/record-sale/primitives"
import { ShortagePanel } from "@/components/record-sale/shortage-panel"
import { ApiError, confirmSazitoOrder, stockCheck, type DiscountReason, type Kit, type PaymentMethod, type SazitoDraft, type SazitoOrder, type StockCheck } from "@/lib/api"
import { stockCheckBody } from "@/lib/awaiting"
import { formatJalali, formatJalaliDateTime } from "@/lib/jalali"
import { formatMoney } from "@/lib/money"
import { confirmBody, decideOnce, firstChoice, isStale, otherName, readiness, stillThere, type Choice } from "@/lib/sazito"
import { useCanWrite } from "@/lib/use-session"
import { cn } from "@/lib/utils"
import { ChoiceMenu, problemOf, type Problem } from "./bits"
import { ACCEPT_TEXT, Q, SAZITO_STATUS, issueText, paymentWaits } from "./copy"
import { IgnoreDialog, LinkDialog } from "./dialogs"

export type Lists = { kits: Kit[]; methods: PaymentMethod[]; reasons: DiscountReason[] }

const NO_KIT = "none"

/** One waiting order: who, what, how much, what still stops it, the packaging, and «تأیید و ثبت». */
export function NewCard({
  order,
  draft,
  lists,
  timeZone,
  mobile,
  onDone,
  onStale,
  moving,
}: {
  order: SazitoOrder
  draft: SazitoDraft
  lists: Lists
  timeZone: string
  mobile: boolean
  /** Decided: the card goes away, with this message. */
  onDone: (message: string) => void
  /** Another version of the order (or another decision) exists: it is read again, and the page says why. */
  onStale: (why: string) => void
  /** Another card has just gone and this one may have slid under the pointer: the click was not meant for it. */
  moving: () => boolean
}) {
  const id = React.useId()
  const canWrite = useCanWrite()
  const [picked, setChoice] = React.useState<Choice>(() => firstChoice(draft.suggested_packaging_kit_id, lists.kits.map((k) => k.id)))
  const [busy, setBusy] = React.useState(false)
  const [problem, setProblem] = React.useState<Problem | null>(null)
  const [short, setShort] = React.useState<StockCheck | null>(null)
  const [dialog, setDialog] = React.useState<{ kind: "link"; orderId: number | null } | { kind: "ignore" } | null>(null)

  const s = order.snapshot
  const ids = (list: { id: number }[]) => list.map((x) => x.id)
  const choice = stillThere(picked, ids(lists.kits), ids(lists.methods), ids(lists.reasons))
  const state = readiness(draft.issues, choice)
  const blocks = draft.issues.filter((i) => i.kind === "BLOCK")
  const accepts = draft.issues.filter((i) => i.kind === "ACCEPT")
  const offered = lists.reasons.find((r) => r.id === draft.suggested_sale_reason_id)
  const saleDiscount = draft.sale.items.reduce((sum, i) => sum + i.discount_amount, 0)
  const asks = (code: string) => draft.issues.some((i) => i.code === code)
  const change = (patch: Partial<Choice>) => {
    setChoice((c) => ({ ...c, ...patch }))
    setProblem(null)
    setShort(null)
  }

  const confirm = async (awaiting: boolean) => {
    const body = confirmBody(order.fingerprint, draft.issues, choice, awaiting)
    if (!body || !state.ready || busy || moving()) return
    setProblem(null)
    const record = async () => {
      const { waits } = await confirmSazitoOrder(order.sazito_id, body)
      onDone(waits ? Q.confirmedWaiting(order.order_number) : Q.confirmed(order.order_number))
    }
    await decideOnce(setBusy, record, async (e) => {
      const code = e instanceof ApiError ? e.code : null
      if (isStale(code)) {
        onStale(Q.stale[code](order.order_number))
      } else {
        // Short of stock: show everything that is short and offer to record it as waiting for materials, as «ثبت فروش» does.
        const lines = draft.sale.items.map((i) => ({ productId: i.product_id, qty: i.quantity }))
        const ask =
          code === "INSUFFICIENT_STOCK"
            ? stockCheckBody("WEBSITE", lines, choice.kit == null ? { kind: "none" } : { kind: "kit", id: choice.kit })
            : null
        const check = ask ? await stockCheck(ask).catch(() => null) : null
        // Not short any more (the stock came meanwhile): «تأیید و ثبت» comes back.
        setShort(check && check.shortages.length > 0 ? check : null)
        if (check && check.shortages.length > 0) return
        setProblem(code === "MONTH_ALREADY_SETTLED" ? { message: Q.monthSettled, code } : problemOf(e, Q.errorBody))
      }
    })
  }

  return (
    <article aria-labelledby={`${id}-name`} className={cn(cardClass, "flex flex-col gap-3.5", mobile ? "p-3.5" : "p-5")}>
      <header className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 id={`${id}-name`} className="text-base leading-[26px] font-bold text-heading">
            <ItemName>{s.customer_name ?? Q.noName}</ItemName>
          </h3>
          <span className="text-[13px] text-text-2">
            <ItemName>{[s.city, s.province].filter(Boolean).join("، ") || Q.none}</ItemName>
          </span>
          <span className="text-xs text-text-3 tabular-nums">
            {Q.orderNumber("")}
            <bdi dir="ltr">{order.order_number}</bdi>
          </span>
          <span className="text-xs text-text-3 tabular-nums">
            {formatJalaliDateTime(order.placed_at, timeZone)} · {SAZITO_STATUS[order.sazito_status] ?? Q.statusUnknown}
            {s.edits > 0 && ` · ${Q.edited}`}
          </span>
        </div>
        <span className={cn(badgeBase, draft.is_clean === 1 ? "bg-profit-soft text-profit" : "bg-warn-soft text-warn")}>
          {draft.is_clean === 1 ? Q.clean : Q.look}
        </span>
      </header>

      <ul aria-label={Q.items} className="m-0 flex list-none flex-col gap-1.5 rounded-[10px] bg-surface-2 p-3">
        {draft.lines.map((line, i) => (
          <li key={i} className="flex items-start justify-between gap-3 text-sm">
            <span className="flex min-w-0 flex-col">
              <span>
                <b className="tabular-nums">{Q.quantity(line.quantity)}</b> <ItemName>{line.product_name ?? line.title}</ItemName>
              </span>
              {otherName(line.title, line.product_name) && (
                <span className="text-xs text-warn">
                  {Q.inSazito} <ItemName>{line.title}</ItemName>
                </span>
              )}
              {line.product_id == null && <span className="text-xs font-medium text-loss">{Q.unmapped}</span>}
            </span>
            <Money value={line.total} className="shrink-0" />
          </li>
        ))}
        {draft.discounts.map((d, i) => (
          <li key={`d${i}`} className="flex items-start justify-between gap-3 text-[13px] text-text-2">
            <ItemName>{d.label}</ItemName>
            <Money value={-d.amount} className="shrink-0" />
          </li>
        ))}
        <li className="flex items-start justify-between gap-3 text-[13px] text-text-2">
          {Q.shipping}
          <Money value={s.shipping} className="shrink-0" />
        </li>
        <li className="flex items-center justify-between gap-3 border-t border-border pt-1.5 font-bold text-heading">
          {Q.total}
          <Money value={s.total} className="shrink-0 text-base" />
        </li>
      </ul>

      <PaymentLine order={order} />

      {(s.comment || s.shop_note) && (
        <dl className="m-0 flex flex-col gap-1 text-[13px]">
          {[[Q.customerSays, s.comment] as const, [Q.shopNote, s.shop_note] as const].map(
            ([name, text]) =>
              text && (
                <div key={name}>
                  <dt className="inline font-semibold">{name}: </dt>
                  <dd className="m-0 inline">
                    <ItemName>{text}</ItemName>
                  </dd>
                </div>
              )
          )}
        </dl>
      )}

      {blocks.length > 0 && (
        <Alert tone="err" title={Q.blocksTitle}>
          <ul className="m-0 flex list-none flex-col gap-1 p-0">
            {blocks.map((i) => (
              <li key={i.code}>
                {issueText(i.code, order)}{" "}
                {(i.code === "PRODUCT_UNMAPPED" || i.code === "PRODUCT_INACTIVE") && canWrite && (
                  <Link href="/settings/#sazito" className="font-bold whitespace-nowrap text-heading underline underline-offset-4">
                    {Q.toMapping}
                  </Link>
                )}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {accepts.map((i) => (
        <Alert key={i.code} tone="warn" icon="triangle">
          <div className="flex flex-col gap-2">
            <span>{issueText(i.code, order)}</span>
            {i.code === "MAYBE_TYPED" && (
              <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
                {draft.typed_by_hand.map((t) => (
                  <li key={t.order_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-card px-3 py-2">
                    <span className="tabular-nums">
                      <Link href={`/orders/view/?id=${t.order_id}`} className="font-bold text-heading underline underline-offset-4">
                        <bdi dir="ltr">{t.invoice_number ?? t.order_id}</bdi>
                      </Link>{" "}
                      · {formatJalali(t.order_day, "yyyy/MM/dd")} · <Money value={t.customer_total} className={cn(t.same_total === 1 && "font-bold")} />
                    </span>
                    <WriteBtn size="sm" disabled={busy} onClick={() => setDialog({ kind: "link", orderId: t.order_id })}>
                      <Link2 className="size-3.5" />
                      {Q.linkThis}
                    </WriteBtn>
                  </li>
                ))}
              </ul>
            )}
            {canWrite && (
              <label className="flex min-h-9 w-fit cursor-pointer items-center gap-2 font-semibold">
                <input
                  type="checkbox"
                  className="size-[18px] shrink-0 cursor-pointer accent-primary"
                  checked={choice.accepted.includes(i.code)}
                  disabled={busy}
                  onChange={(e) =>
                    change({ accepted: e.target.checked ? [...choice.accepted, i.code] : choice.accepted.filter((c) => c !== i.code) })
                  }
                />
                {ACCEPT_TEXT[i.code]}
              </label>
            )}
          </div>
        </Alert>
      ))}

      {canWrite && blocks.length === 0 && (
        <div className={cn("grid gap-3", !mobile && "grid-cols-2")}>
          {asks("PAYMENT_METHOD") && (
            <Field id={`${id}-method`} label={Q.method}>
              <ChoiceMenu
                id={`${id}-method`}
                label={Q.method}
                value={choice.methodId == null ? null : String(choice.methodId)}
                options={lists.methods.map((m) => ({ value: String(m.id), name: m.name }))}
                placeholder={Q.methodPick}
                missing={choice.methodId == null}
                disabled={busy}
                mobile={mobile}
                onChange={(v) => change({ methodId: Number(v) })}
              />
            </Field>
          )}
          {asks("DISCOUNT_REASON") && (
            <Field id={`${id}-reason`} label={Q.reason}>
              <ChoiceMenu
                id={`${id}-reason`}
                label={Q.reason}
                value={choice.reasonId == null ? null : String(choice.reasonId)}
                options={lists.reasons.map((r) => ({ value: String(r.id), name: r.name }))}
                placeholder={Q.reasonPick}
                missing={choice.reasonId == null}
                disabled={busy}
                mobile={mobile}
                onChange={(v) => change({ reasonId: Number(v) })}
              />
            </Field>
          )}
          {asks("SALE_REASON") && (
            <Field id={`${id}-sale`} label={Q.saleReason} help={Q.saleReasonHelp(formatMoney(saleDiscount))}>
              <ChoiceMenu
                id={`${id}-sale`}
                label={Q.saleReason}
                value={choice.saleReasonId == null ? null : String(choice.saleReasonId)}
                options={lists.reasons.map((r) => ({ value: String(r.id), name: r.name }))}
                placeholder={Q.saleReasonPick}
                missing={choice.saleReasonId == null}
                disabled={busy}
                mobile={mobile}
                onChange={(v) => change({ saleReasonId: Number(v) })}
              />
              {offered && (
                <WriteBtn
                  size="sm"
                  className={cn("w-fit max-w-full", mobile && "h-11")}
                  aria-pressed={choice.saleReasonId === offered.id}
                  disabled={busy}
                  onClick={() => change({ saleReasonId: offered.id })}
                >
                  {choice.saleReasonId === offered.id && <Check className="size-3.5 shrink-0" aria-hidden />}
                  <ItemName>{offered.name}</ItemName>
                </WriteBtn>
              )}
            </Field>
          )}
          <Field
            id={`${id}-kit`}
            label={Q.kit}
            help={choice.kit != null && choice.kit === draft.suggested_packaging_kit_id ? Q.kitSuggested : undefined}
          >
            <ChoiceMenu
              id={`${id}-kit`}
              label={Q.kit}
              value={choice.kit === undefined ? null : choice.kit === null ? NO_KIT : String(choice.kit)}
              options={[...lists.kits.map((k) => ({ value: String(k.id), name: k.name })), { value: NO_KIT, name: Q.kitNone }]}
              placeholder={Q.kitPick}
              missing={choice.kit === undefined}
              disabled={busy}
              mobile={mobile}
              onChange={(v) => change({ kit: v === NO_KIT ? null : Number(v) })}
            />
          </Field>
        </div>
      )}

      {short && <ShortagePanel check={short} status="PAID" disabled={!state.ready} saving={busy} onRecord={() => void confirm(true)} />}
      {problem && (
        <Alert tone="err">
          {problem.message}
          <ErrorCodeLine code={problem.code} />
        </Alert>
      )}

      {canWrite && (
        <footer className={cn("flex gap-2", mobile ? "flex-col" : "flex-wrap items-center")}>
          {blocks.length === 0 && !short && (
            <WriteBtn
              variant="primary"
              size={mobile ? "lg" : "md"}
              className={mobile ? "w-full" : undefined}
              disabled={!state.ready || busy}
              aria-busy={busy || undefined}
              onClick={() => void confirm(false)}
            >
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
              {busy ? Q.confirming : Q.confirm}
            </WriteBtn>
          )}
          {blocks.length === 0 && state.open.length > 0 && (
            <span role="status" className="flex items-center gap-1.5 text-xs font-medium text-warn">
              <CircleAlert className="size-3.5 shrink-0" aria-hidden />
              {Q.left(state.open.map((c) => Q.leftNames[c] ?? c).join("، "))}
            </span>
          )}
          <div className={cn("flex gap-2", mobile ? "justify-between" : "ms-auto")}>
            <WriteBtn variant="ghost" size="sm" className={mobile ? "h-11" : undefined} disabled={busy} onClick={() => setDialog({ kind: "link", orderId: null })}>
              {Q.link}
            </WriteBtn>
            <WriteBtn variant="ghost" size="sm" className={mobile ? "h-11" : undefined} disabled={busy} onClick={() => setDialog({ kind: "ignore" })}>
              {Q.ignore}
            </WriteBtn>
          </div>
        </footer>
      )}

      {dialog?.kind === "link" && (
        <LinkDialog order={order} first={dialog.orderId} timeZone={timeZone} mobile={mobile} onClose={() => setDialog(null)} onDone={onDone} onStale={onStale} />
      )}
      {dialog?.kind === "ignore" && (
        <IgnoreDialog order={order} mobile={mobile} onClose={() => setDialog(null)} onDone={onDone} onStale={onStale} />
      )}
    </article>
  )
}

function Field({ id, label, help, children }: { id: string; label: string; help?: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {help && <Help>{help}</Help>}
    </div>
  )
}

/** Which gateway, how much, and whether it is paid. */
function PaymentLine({ order }: { order: SazitoOrder }) {
  const s = order.snapshot
  const waits = paymentWaits(order)
  const names = [...new Set(s.payments.map((p) => p.title || Q.gatewayUnnamed))].join("، ")
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
      <span className="font-semibold">{Q.payment}:</span>
      <span
        className={cn(
          "inline-flex h-6 items-center rounded-md px-2 text-xs font-semibold whitespace-nowrap",
          s.is_paid === 1 ? "bg-profit-soft text-profit" : waits ? "bg-warn-soft text-warn" : "bg-loss-soft text-loss"
        )}
      >
        {s.is_paid === 1 ? Q.paid : waits ? Q.paymentWaits : Q.notPaid}
      </span>
      {s.is_paid === 1 && <Money value={s.paid} className={cn(s.paid !== s.total && "font-bold text-loss")} />}
      {names && <ItemName className="text-text-2">{names}</ItemName>}
    </div>
  )
}
