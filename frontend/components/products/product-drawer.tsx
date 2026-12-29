"use client"

// writes: opened only from components/products/products-page.tsx
import * as React from "react"
import Link from "next/link"
import { Ban, CircleAlert, Lock, RotateCcw } from "lucide-react"
import { Btn, MoneyInput } from "@/components/record-sale/primitives"
import {
  ApiError,
  createProduct,
  renameProduct,
  setMadeToOrder,
  setProductCategory,
  updateProductPrices,
  type CategoryTree,
  type Product,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import { P } from "./copy"
import { DrawerShell, FieldError, SaveError, Switch, textInputClass } from "./drawer-shell"
import { nameDuplicateMessage } from "@/components/common/copy"
import { duplicateEntity, isNameDuplicate } from "@/lib/error-codes"
import { CategoryPicker } from "./category-picker"
import { costLines, costState, unusedAverage } from "./figures"
import { prefillCost } from "@/lib/product-cost"
import { canSetProductCost } from "@/lib/set-cost"
import { CorrectCostButton, SetCostField } from "./set-cost"

function errorOf(error: unknown): { message: string; code: string } {
  if (error instanceof ApiError) {
    return {
      message: error.message,
      code: error.status === 0 ? "NET_TIMEOUT" : (error.code ?? `PRODUCTS_${error.status}`),
    }
  }
  return { message: String(error), code: "UNKNOWN" }
}

function Field({ label, htmlFor, children }: { label: React.ReactNode; htmlFor?: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      {htmlFor ? (
        <label htmlFor={htmlFor} className="text-[13px] font-semibold">
          {label}
        </label>
      ) : (
        <span className="text-[13px] font-semibold">{label}</span>
      )}
      {children}
    </div>
  )
}

/** Add product (empty form) and edit product (prices + made-to-order) in one drawer. */
export function ProductDrawer({
  open,
  product,
  mobile,
  onClose,
  onSaved,
  onDeactivate,
  onReactivate,
  onSetCost,
  onCostAlreadySet,
  onCorrectCost,
  tree,
}: {
  open: boolean
  /** null = add mode. */
  product: Product | null
  mobile: boolean
  onClose: () => void
  /** `close` is false for the made-to-order switch, which saves on its own. */
  onSaved: (p: Product, toast: string, close?: boolean) => void
  onDeactivate: (p: Product) => void
  onReactivate: (p: Product) => void
  /** «ثبت بها» (no cost, stock held): saves on its own and leaves the drawer open. */
  onSetCost: (p: Product, cost: number) => Promise<void>
  onCostAlreadySet: () => void
  /** «اصلاح بها»: replaces an existing cost and leaves the drawer open. */
  onCorrectCost: (p: Product, cost: number, expected: number) => Promise<void>
  /** The PRODUCT category tree (inactive nodes included; the picker hides them). */
  tree: CategoryTree[]
}) {
  const editing = product != null
  const [name, setName] = React.useState("")
  const [category, setCategory] = React.useState<number | null>(null)
  const [categoryError, setCategoryError] = React.useState<string | null>(null)
  /** Integer Rial; null while MoneyInput holds text that gives no exact amount — blocks save. */
  const [retail, setRetail] = React.useState<number | null>(0)
  const [wholesale, setWholesale] = React.useState<number | null>(0)
  const [madeToOrder, setMto] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [mtoBusy, setMtoBusy] = React.useState(false)
  const [error, setError] = React.useState<{ message: string; code: string } | null>(null)
  const [duplicateName, setDuplicateName] = React.useState<string | null>(null)
  const [mtoError, setMtoError] = React.useState<string | null>(null)
  const [touched, setTouched] = React.useState(false)

  // Re-seed the form whenever the drawer opens (or switches product).
  const seedKey = open ? `${product?.id ?? "new"}` : ""
  const [seeded, setSeeded] = React.useState("")
  if (seedKey && seeded !== seedKey) {
    setSeeded(seedKey)
    setName(product?.name ?? "")
    setCategory(product?.category_id ?? null)
    setCategoryError(null)
    setRetail(product?.retail_price ?? 0)
    setWholesale(product?.wholesale_price ?? 0)
    setMto(!!product?.made_to_order)
    setError(null)
    setMtoError(null)
    setDuplicateName(null)
    setTouched(false)
  } else if (!seedKey && seeded) {
    setSeeded("")
  }

  const wholesaleAbove = retail !== null && wholesale !== null && wholesale > retail
  const nameError = touched && !name.trim()
  const categoryMissing = touched && category == null
  const categoryMessage = categoryMissing ? P.categoryRequired : categoryError

  const save = async () => {
    setTouched(true)
    setError(null)
    setCategoryError(null)
    setDuplicateName(null)
    if (category == null || !name.trim() || retail === null || wholesale === null) return
    setBusy(true)
    try {
      if (!editing) {
        const created = await createProduct({
          name: name.trim(),
          category_id: category,
          retail_price: retail,
          wholesale_price: wholesale,
          made_to_order: madeToOrder,
        })
        onSaved(created, P.toastProductAdded(created.name))
        return
      }
      // Send only what changed: the name, the category move and the prices are
      // separate endpoints, and the API leaves omitted prices untouched.
      const changes: { retail_price?: number; wholesale_price?: number } = {}
      if (retail !== product.retail_price) changes.retail_price = retail
      if (wholesale !== product.wholesale_price) changes.wholesale_price = wholesale
      const moved = category !== product.category_id
      const renamed = name.trim() !== product.name
      if (!renamed && !moved && Object.keys(changes).length === 0) {
        onClose()
        return
      }
      let updated = product
      // First, so a taken name is reported before anything else is saved.
      if (renamed) {
        updated = await renameProduct(product.id, name.trim())
        onSaved(updated, P.toastSaved, false)
      }
      if (moved) {
        updated = await setProductCategory(product.id, category)
        // Keep the move even if the price save below fails.
        onSaved(updated, P.toastSaved, false)
      }
      if (Object.keys(changes).length > 0) updated = await updateProductPrices(product.id, changes)
      onSaved(updated, P.toastSaved)
    } catch (e) {
      if (e instanceof ApiError && e.status === 422 && e.field === "category_id") {
        // The tree changed since this page loaded (e.g. a subcategory was
        // added, or the category was deactivated, in another tab).
        setCategoryError(e.code === "CATEGORY_HAS_SUBCATEGORIES" ? P.categoryHasChildren : P.categoryUnavailable)
      } else if (e instanceof ApiError && isNameDuplicate(e)) {
        setDuplicateName(nameDuplicateMessage(duplicateEntity(e)))
      } else {
        setError(errorOf(e))
      }
    } finally {
      setBusy(false)
    }
  }

  /** Its own call: the backend refuses "on" without a recipe (422 made_to_order). */
  const toggleMto = async (next: boolean) => {
    if (!product) {
      setMto(next)
      return
    }
    setMtoError(null)
    setMtoBusy(true)
    try {
      const updated = await setMadeToOrder(product.id, next)
      setMto(!!updated.made_to_order)
      onSaved(updated, P.toastSaved, false)
    } catch (e) {
      setMto(!!product.made_to_order)
      if (e instanceof ApiError && e.status === 422 && e.field === "made_to_order") {
        setMtoError(P.madeToOrderNoRecipe)
      } else {
        setError(errorOf(e))
      }
    } finally {
      setMtoBusy(false)
    }
  }

  const cost = product ? costState({ ...product, made_to_order: madeToOrder ? 1 : 0 }) : null
  const leftover = product ? unusedAverage({ ...product, made_to_order: madeToOrder ? 1 : 0 }) : null
  const anyBusy = busy || mtoBusy

  return (
    <DrawerShell
      open={open}
      onOpenChange={(o) => !o && onClose()}
      mobile={mobile}
      title={editing ? P.editProductTitle : P.addProductTitle}
      busy={anyBusy}
      footer={
        <>
          <Btn variant="primary" disabled={anyBusy} aria-busy={busy || undefined} onClick={save}>
            {busy && <span className="size-4 animate-spin rounded-full border-2 border-white/40 border-t-white" aria-hidden />}
            {P.save}
          </Btn>
          <Btn disabled={anyBusy} onClick={onClose}>
            {P.cancel}
          </Btn>
          <span className="grow" />
          {editing && product.is_active === 1 && (
            <Btn
              size="sm"
              className="border-loss-border text-loss hover:bg-loss-soft"
              disabled={anyBusy}
              onClick={() => onDeactivate(product)}
            >
              <Ban className="size-3.5" />
              {P.deactivate}
            </Btn>
          )}
          {editing && product.is_active !== 1 && (
            <Btn size="sm" disabled={anyBusy} onClick={() => onReactivate(product)}>
              <RotateCcw className="size-3.5" />
              {P.reactivate}
            </Btn>
          )}
        </>
      }
    >
      {error && <SaveError {...error} />}

      <Field label={P.fieldName} htmlFor="pf-name">
        <input
          id="pf-name"
          value={name}
          onChange={(e) => {
            setName(e.target.value)
            setDuplicateName(null)
          }}
          className={textInputClass(mobile, nameError || duplicateName != null)}
          aria-invalid={nameError || duplicateName != null || undefined}
        />
        {nameError && <FieldError>{P.nameRequired}</FieldError>}
        {duplicateName && <FieldError>{duplicateName}</FieldError>}
        {editing && name.trim() !== product.name && (
          <span role="status" className="text-xs text-warn">
            {P.renameWarning}
          </span>
        )}
      </Field>

      <Field label={P.fieldCategory} htmlFor="pf-category">
        <CategoryPicker
          id="pf-category"
          tree={tree}
          value={category}
          onChange={(v) => {
            setCategory(v)
            setCategoryError(null)
          }}
          mobile={mobile}
          error={!!categoryMessage}
        />
        {categoryMessage && <FieldError>{categoryMessage}</FieldError>}
      </Field>

      <div className="grid grid-cols-2 gap-3">
        <Field label={P.fieldRetail} htmlFor="pf-retail">
          <MoneyInput id="pf-retail" value={retail} onValue={(v) => setRetail(v ?? null)} className={mobile ? "h-11" : undefined} />
        </Field>
        <Field label={P.fieldWholesale} htmlFor="pf-wholesale">
          <MoneyInput
            id="pf-wholesale"
            value={wholesale}
            onValue={(v) => setWholesale(v ?? null)}
            tone={wholesaleAbove ? "warn" : null}
            className={mobile ? "h-11" : undefined}
          />
        </Field>
      </div>
      {wholesaleAbove && (
        <span role="status" className="-mt-2 text-xs text-warn">
          {P.wholesaleAboveRetail}
        </span>
      )}

      {editing && cost && (
        <div
          className={cn(
            "flex flex-col gap-1.5 rounded-[10px] p-3",
            cost.kind === "missing" ? "bg-loss-soft" : "bg-surface-2"
          )}
        >
          <span className="flex items-center gap-1.5 text-[13px] font-semibold">
            <Lock className="size-3.5" aria-hidden />
            {P.fieldCost}
          </span>
          {costLines({ ...product, made_to_order: madeToOrder ? 1 : 0 }).map((line, i) => (
            <span
              key={i}
              className={cn(
                "tabular-nums",
                i === 0 ? "font-bold" : "text-sm text-text-2",
                cost.kind === "missing" && line.tag === "unknown" && "text-loss",
                line.tag === "incomplete" && "text-warn"
              )}
            >
              {cost.kind === "missing" && line.tag === "unknown" ? P.noCost : P.costLineText(line)}
            </span>
          ))}
          {cost.kind === "fromRecipe" && <span className="text-xs text-text-3">{P.fromRecipe}</span>}
          {leftover != null && <span className="text-xs text-text-3 tabular-nums">{P.unusedAverage(leftover)}</span>}
          {cost.kind === "missing" && (
            <span className="flex items-start gap-1.5 text-xs font-medium text-loss">
              <CircleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {P.costMissingErr}
            </span>
          )}
          {product.unit_cost != null && (
            <CorrectCostButton
              key={product.id}
              mobile={mobile}
              item={{ kind: "product", id: product.id, name: product.name, unit: "عدد", current_stock: product.current_stock }}
              current={product.unit_cost}
              onSave={(next, expected) => onCorrectCost(product, next, expected)}
            />
          )}
          {cost.kind === "missing" && canSetProductCost(product) && (
            <div className="flex flex-col gap-2 border-t border-border pt-3">
              <span className="text-[13px] font-semibold">{P.setCost}</span>
              <SetCostField
                key={product.id}
                mobile={mobile}
                item={{ kind: "product", id: product.id, name: product.name, unit: "عدد", current_stock: product.current_stock }}
                prefill={prefillCost(product)}
                onSave={(cost) => onSetCost(product, cost)}
                onAlreadySet={onCostAlreadySet}
              />
              <span className="text-xs text-text-3">{P.setCostDrawerHelp}</span>
            </div>
          )}
          <span className="text-xs text-text-3">{cost.kind === "fromRecipe" ? P.costFromRecipeHelp : P.costHelp}</span>
          {cost.kind === "missing" && (
            <span className="flex gap-3 text-xs font-bold">
              <Link href="/purchases" className="text-heading hover:text-primary">
                {P.bannerPurchase}
              </Link>
              <Link href="/production" className="text-heading hover:text-primary">
                {P.bannerProduction}
              </Link>
            </span>
          )}
        </div>
      )}

      {editing && (
        <Field label={P.fieldStock}>
          <div className="flex h-10 items-center rounded-lg border border-border bg-surface-2 px-3 text-sm text-text-3 tabular-nums">
            {P.stockUnits(product.current_stock)}
          </div>
          <span className="text-xs text-text-3">{P.stockHelp}</span>
        </Field>
      )}

      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2.5">
          <Switch
            id="pf-mto"
            checked={madeToOrder}
            onChange={toggleMto}
            disabled={mtoBusy || (editing && product.is_active !== 1)}
            labelledBy="pf-mto-label"
          />
          <span id="pf-mto-label" className="text-[13px] font-semibold">
            {P.fieldMadeToOrder}
          </span>
          {mtoBusy && (
            <span className="size-3.5 animate-spin rounded-full border-2 border-text-3/40 border-t-text-3" aria-hidden />
          )}
        </div>
        <span className="text-xs text-text-3">
          {editing ? P.madeToOrderHelp : madeToOrder ? P.madeToOrderCreateHelp : P.madeToOrderHelp}
        </span>
        {mtoError && <FieldError>{mtoError}</FieldError>}
      </div>

    </DrawerShell>
  )
}
