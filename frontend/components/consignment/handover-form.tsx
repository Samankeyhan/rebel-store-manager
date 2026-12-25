"use client"

// writes: screen /consignment/new
import * as React from "react"
import { PreviewError } from "@/components/common/preview-error"
import { ItemName } from "@/components/common/item-name"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { Loader2, Trash2 } from "lucide-react"
import { useIsMobile } from "@/hooks/use-mobile"
import { DateField } from "@/components/common/date-field"
import { ItemPicker, type PickerItem } from "@/components/common/item-picker"
import { Money } from "@/components/common/money"
import { SaveError, textInputClass } from "@/components/products/drawer-shell"
import { Alert, Btn, btnClass, cardClass, Help, InlineMessage, Label, MoneyInput, Stepper } from "@/components/record-sale/primitives"
import {
  ApiError,
  createHandover,
  getCatalog,
  listConsignees,
  previewHandover,
  type Consignee,
  type HandoverCreate,
  type HandoverPreview,
  type Catalog,
} from "@/lib/api"
import { categoryPath } from "@/lib/category-path"
import { bpsToPercentText, blockerAsError, classifyConsignmentError, defaultUnitPrice, percentTextToBps } from "@/lib/consignment"
import { formatQuantity, toPersianDigits } from "@/lib/persian-numbers"
import { useCurrency } from "@/lib/use-currency"
import { cn } from "@/lib/utils"
import { codeOf, useStoreDay } from "./bits"
import { C, errorText } from "./copy"

type Product = Catalog["products"][number]
/** `touched`: the price was typed (null = the typed text is not an exact amount); untouched lines follow the default. */
type Row = { key: number; productId: number; qty: number; touched: boolean; price: number | null }
/** The preview answer for one request (its JSON key); an answer for an older request is ignored. */
type PreviewResult = { key: string; data: HandoverPreview | null; error?: unknown }

const PREVIEW_DELAY_MS = 350

/**
 * «تحویل امانی»: goods handed to a consignee. Consignee, day, the discount of this hand-over (percent, prefilled from the
 * consignee's default), a note, and the product lines (the product picker of the sale form; the price starts at retail
 * minus the discount and every price can be typed). The figures that matter (frozen cost, units from stock / to make, the
 * materials a made unit consumes, every refusal) come from POST /consignments/preview, the same checks the save makes.
 */
export function HandoverForm() {
  useCurrency()
  const mobile = useIsMobile()
  const router = useRouter()
  const params = useSearchParams()
  const { today } = useStoreDay()
  const wanted = /^\d+$/.test(params.get("consignee") ?? "") ? Number(params.get("consignee")) : null

  const [consignees, setConsignees] = React.useState<Consignee[] | null>(null)
  const [catalog, setCatalog] = React.useState<Catalog | null>(null)
  const [loadError, setLoadError] = React.useState(false)
  const [attempt, setAttempt] = React.useState(0)

  const [consigneeId, setConsigneeId] = React.useState<number | null>(null)
  const [day, setDay] = React.useState(() => "")
  const [discountText, setDiscountText] = React.useState("0")
  const [notes, setNotes] = React.useState("")
  const [rows, setRows] = React.useState<Row[]>([])
  const nextKey = React.useRef(1)
  const [result, setResult] = React.useState<PreviewResult | null>(null)
  const [previewAttempt, setPreviewAttempt] = React.useState(0)
  const [busy, setBusy] = React.useState(false)
  const [saveError, setSaveError] = React.useState<{ message: string; code: string } | null>(null)
  const [refusal, setRefusal] = React.useState<string | null>(null)

  React.useEffect(() => {
    let cancelled = false
    Promise.all([listConsignees(), getCatalog()]).then(
      ([people, cat]) => {
        if (cancelled) return
        const active = people.filter((p) => p.is_active === 1).sort((a, b) => a.name.localeCompare(b.name, "fa"))
        setConsignees(active)
        setCatalog(cat)
        const first = active.find((p) => p.id === wanted)
        if (first) {
          setConsigneeId(first.id)
          setDiscountText(toPersianDigits(bpsToPercentText(first.default_discount_bps)))
        }
      },
      () => !cancelled && setLoadError(true)
    )
    return () => {
      cancelled = true
    }
  }, [attempt, wanted])

  const todayIso = today()
  const dayValue = day || todayIso
  const bps = percentTextToBps(discountText)
  const products = React.useMemo(() => (catalog?.products ?? []).filter((p) => p.is_active === 1), [catalog])
  const productById = React.useMemo(() => new Map((catalog?.products ?? []).map((p) => [p.id, p])), [catalog])

  const priceOf = (row: Row): number | null => {
    if (row.touched) return row.price
    const product = productById.get(row.productId)
    return product && bps !== null ? defaultUnitPrice(product.retail_price, bps) : null
  }

  const pickConsignee = (id: number) => {
    setConsigneeId(id)
    const c = consignees?.find((p) => p.id === id)
    if (c) setDiscountText(toPersianDigits(bpsToPercentText(c.default_discount_bps)))
    setRefusal(null)
  }
  const addProduct = (id: number) => {
    setRows((rs) => (rs.some((r) => r.productId === id) ? rs : [...rs, { key: nextKey.current++, productId: id, qty: 1, touched: false, price: null }]))
    setRefusal(null)
  }

  // The request the preview and the save send: untouched prices are left to the server's default.
  const body: HandoverCreate | null = (() => {
    if (consigneeId === null || rows.length === 0 || bps === null) return null
    if (rows.some((r) => r.qty < 1 || (r.touched && r.price === null))) return null
    return {
      consignee_id: consigneeId,
      handover_date: dayValue,
      discount_bps: bps,
      notes: notes.trim() || null,
      lines: rows.map((r) => ({ product_id: r.productId, quantity: r.qty, unit_price: r.touched ? r.price : null })),
    }
  })()
  const bodyKey = body ? JSON.stringify(body) : ""

  React.useEffect(() => {
    if (!bodyKey) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      previewHandover(JSON.parse(bodyKey) as HandoverCreate).then(
        (data) => !cancelled && setResult({ key: bodyKey, data }),
        (error: unknown) => !cancelled && setResult({ key: bodyKey, data: null, error })
      )
    }, PREVIEW_DELAY_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [bodyKey, previewAttempt])

  const current = bodyKey && result?.key === bodyKey ? result : null
  const preview = { idle: !bodyKey, loading: !!bodyKey && current === null, error: current !== null && current.data === null }
  const ready = current?.data ?? null
  const blockers = ready?.blockers ?? []
  const blockerTexts = blockers.map((b) => errorText(classifyConsignmentError(blockerAsError(b))) || b.code)
  const canSave = body !== null && ready !== null && blockers.length === 0 && !busy

  const save = async () => {
    if (!body || !canSave) return
    setBusy(true)
    setSaveError(null)
    setRefusal(null)
    try {
      const made = await createHandover(body)
      router.push(`/consignment/handover/?id=${made.id}`)
    } catch (e) {
      const text = e instanceof ApiError && e.status !== 0 && e.code ? errorText(classifyConsignmentError(e)) : ""
      if (text) setRefusal(text)
      else setSaveError(e instanceof ApiError ? { message: e.message, code: codeOf(e, "HANDOVER") } : { message: String(e), code: "UNKNOWN" })
      setBusy(false)
    }
  }

  if (loadError)
    return (
      <Alert tone="err" title={C.errorTitle} action={<Btn size="sm" onClick={() => { setLoadError(false); setAttempt((a) => a + 1) }}>{C.retryLabel}</Btn>}>
        {C.errorBody}
      </Alert>
    )
  if (consignees === null || catalog === null) return <div aria-busy="true" aria-label={C.loadingAria} className="h-40 animate-pulse rounded-xl bg-surface-2" />

  const consigneeItems: PickerItem[] = consignees.map((c) => ({ id: c.id, name: c.name }))
  const productItems: PickerItem[] = products
    .filter((p) => !rows.some((r) => r.productId === p.id))
    .map((p) => ({
      id: p.id,
      name: p.name,
      sub: p.made_to_order ? C.formMadeToOrder : categoryPath(p),
      pill: p.current_stock === 0 && !p.made_to_order ? { text: C.formStock(0), tone: "out" as const } : { text: C.formStock(p.current_stock), tone: "neutral" as const },
    }))

  const lineView = (row: Row, index: number) => {
    const product = productById.get(row.productId) as Product | undefined
    const price = priceOf(row)
    const pl = ready?.lines.find((l) => l.index === index)
    return (
      <li key={row.key} className="flex flex-col gap-2.5 border-b border-border py-3.5 last:border-b-0">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <ItemName className="text-sm font-bold">{product?.name ?? "—"}</ItemName>
            {product && (
              <span className="text-xs text-text-3">
                {C.formRetail} <Money value={product.retail_price} />
                {product.made_to_order ? ` · ${C.formMadeToOrder}` : ""}
              </span>
            )}
          </div>
          <Btn variant="ghost" size="sm" className="size-9 shrink-0 px-0" aria-label={`${C.formRemove} — ${product?.name ?? ""}`} onClick={() => setRows((rs) => rs.filter((r) => r.key !== row.key))}>
            <Trash2 className="size-4" />
          </Btn>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label>{C.formQty}</Label>
            <Stepper
              value={row.qty}
              size={mobile ? "mobile" : "md"}
              inputLabel={C.formQty}
              tone={row.qty < 1 ? "error" : null}
              onValue={(n) => setRows((rs) => rs.map((r) => (r.key === row.key ? { ...r, qty: n } : r)))}
            />
          </div>
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`ho-price-${row.key}`}>{C.formPrice}</Label>
            <MoneyInput
              id={`ho-price-${row.key}`}
              value={price}
              onValue={(v) => setRows((rs) => rs.map((r) => (r.key === row.key ? { ...r, touched: true, price: v ?? null } : r)))}
              tone={row.touched && row.price === null ? "error" : null}
              className={mobile ? "h-11" : undefined}
            />
          </div>
        </div>
        {row.touched && row.price === null && <InlineMessage severity="error">{C.priceInvalid}</InlineMessage>}
        {pl && pl.unit_cost !== null && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-2">
            <span>
              {C.formCost} <Money value={pl.unit_cost} />
            </span>
            {pl.made_to_order === 1 && pl.from_stock !== null && pl.to_make !== null && <span>{C.formMadeToOrderNote(pl.from_stock, pl.to_make)}</span>}
          </div>
        )}
      </li>
    )
  }

  const summary = (
    <section className={cn(cardClass, "flex flex-col gap-3 p-4")} aria-live="polite">
      {preview.idle && <Help>{C.formNoLines}</Help>}
      {preview.loading && <Help>{C.previewLoading}</Help>}
      {preview.error && <PreviewError error={current?.error} onRetry={() => { setResult(null); setPreviewAttempt((a) => a + 1) }} />}
      {ready && (
        <>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-[13px]">
            <dt className="text-text-3">{C.formTotal}</dt>
            <dd className="text-end font-bold">
              <Money value={ready.total_price} />
            </dd>
            <dt className="text-text-3">{C.formTotalCost}</dt>
            <dd className="text-end">
              <Money value={ready.total_cost} />
            </dd>
          </dl>
          {ready.materials.length > 0 && (
            <div className="flex flex-col gap-1 border-t border-border pt-2.5 text-xs text-text-2">
              <b className="text-[13px] text-heading">{C.formMaterials}</b>
              {ready.materials.map((m) => (
                <span key={m.item_id}>{C.formMaterialLine(m.name, formatQuantity(m.quantity), m.unit)}</span>
              ))}
            </div>
          )}
          <Help>{C.formPreviewNote}</Help>
        </>
      )}
      {blockerTexts.length > 0 && (
        <Alert tone="err" title={C.formBlocked}>
          <ul className="flex flex-col gap-1">
            {blockerTexts.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
        </Alert>
      )}
      {refusal && <Alert tone="err">{refusal}</Alert>}
      {saveError && <SaveError {...saveError} />}
    </section>
  )

  const saveButton = (
    <Btn variant="primary" size={mobile ? "lg" : "md"} className="grow" disabled={!canSave} aria-busy={busy || undefined} onClick={save}>
      {busy && <Loader2 className="size-4 animate-spin" />}
      {C.formSave}
    </Btn>
  )

  const form = (
    <div className="flex min-w-0 flex-col gap-4">
      <section className={cn(cardClass, "flex flex-col gap-3.5 p-4")}>
        <p className="text-[13px] leading-[1.8] text-text-2">{C.formHelp}</p>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ho-consignee">{C.formConsignee}</Label>
          <ItemPicker
            id="ho-consignee"
            items={consigneeItems}
            value={consigneeId}
            onPick={pickConsignee}
            placeholder={C.formConsigneePh}
            searchLabel={C.formConsigneeSearch}
            emptyText={C.formNoConsignee}
            noMatchText={C.formNoMatch}
            mobile={mobile}
          />
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="ho-day">{C.formDay}</Label>
            <DateField id="ho-day" value={dayValue} today={todayIso} onChange={setDay} todayLabel={C.today} mobile={mobile} />
          </div>
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="ho-discount">{C.formDiscount}</Label>
            <input
              id="ho-discount"
              inputMode="decimal"
              dir="ltr"
              value={discountText}
              onChange={(e) => setDiscountText(e.target.value)}
              autoComplete="off"
              aria-invalid={bps === null || undefined}
              className={cn(textInputClass(mobile, bps === null), "text-right tabular-nums")}
            />
          </div>
        </div>
        {bps === null ? <InlineMessage severity="error">{C.discountInvalid}</InlineMessage> : <Help>{C.formDiscountHelp}</Help>}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ho-notes" optional>
            {C.formNotes}
          </Label>
          <input id="ho-notes" value={notes} onChange={(e) => setNotes(e.target.value)} className={textInputClass(mobile)} />
        </div>
      </section>

      <section className={cn(cardClass, "flex flex-col gap-2 p-4")}>
        <h2 className="text-[15px] font-bold text-heading">{C.formProducts}</h2>
        <ItemPicker
          id="ho-add-product"
          items={productItems}
          value={null}
          onPick={addProduct}
          placeholder={C.formAddProduct}
          searchLabel={C.formProductSearch}
          emptyText={C.formNoProducts}
          noMatchText={C.formProductNoMatch}
          mobile={mobile}
        />
        {rows.length > 0 && <ul className="mt-1 flex flex-col">{rows.map(lineView)}</ul>}
      </section>
    </div>
  )

  if (mobile)
    return (
      <div className="flex flex-col gap-4 pb-28">
        {form}
        {summary}
        <div className="fixed inset-x-0 bottom-0 z-30 flex gap-2 border-t border-border bg-card px-4 pt-3 pb-5">
          {saveButton}
          <Link href="/consignment/" className={btnClass("outline", "lg")}>
            {C.cancel}
          </Link>
        </div>
      </div>
    )

  return (
    <div className="flex flex-col items-stretch gap-6 xl:flex-row xl:items-start">
      <div className="min-w-0 grow">{form}</div>
      <div className="flex w-full shrink-0 flex-col gap-3 xl:sticky xl:top-4 xl:w-[360px]">
        {summary}
        <div className="flex gap-2">
          {saveButton}
          <Link href="/consignment/" className={btnClass("outline")}>
            {C.cancel}
          </Link>
        </div>
      </div>
    </div>
  )
}
