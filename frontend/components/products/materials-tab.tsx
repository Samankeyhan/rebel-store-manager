"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { Ban, MoreHorizontal, Pencil, RotateCcw } from "lucide-react"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import Link from "next/link"
import { Btn, btnClass, cardClass } from "@/components/record-sale/primitives"
import type { Material } from "@/lib/api"
import { categoryPath } from "@/lib/category-path"
import { formatQuantity } from "@/lib/persian-numbers"
import { stocktakeMaterialHref } from "@/lib/stocktake-link"
import { Money, UnitCost } from "@/components/common/money"
import { cn } from "@/lib/utils"
import { ActiveBadge, Chip, TypeBadge } from "./badges"
import { P } from "./copy"
import { inventoryValue, unitLabel } from "./figures"
import { SetCostField } from "./set-cost"
import { WriteBtn, WriteOnly } from "@/components/common/write-only"
import { useCanWrite } from "@/lib/use-session"

const pillClass = "inline-flex h-[22px] items-center rounded-md px-2 text-[11.5px] font-semibold whitespace-nowrap tabular-nums"

/** Stock, plus «کم‌موجودی» when the API flags it (is_low_stock: db/materials.py owns the rule). */
function StockCell({ m }: { m: Material }) {
  if (m.type === "SERVICE" || m.current_stock == null) return <Chip>{P.noStock}</Chip>
  if (m.current_stock <= 0) return <span className={cn(pillClass, "bg-loss-soft text-loss")}>{P.outOfStock}</span>
  const qty = `${formatQuantity(m.current_stock)} ${unitLabel(m.unit)}`
  if (m.is_low_stock !== 1) return <span className={cn(pillClass, "bg-surface-2 text-text-2")}>{qty}</span>
  return (
    <span className="inline-flex items-center gap-1">
      <span className={cn(pillClass, "bg-warn-soft text-warn")}>{qty}</span>
      <span className={cn(pillClass, "bg-warn-soft text-warn")}>{P.lowStock}</span>
    </span>
  )
}

/** «متریال‌های بدون بها»: active materials at cost 0 with stock, or that make a recipe «ناقص». Each opens its drawer. */
function NoCostMaterials({
  materials,
  mobile,
  onEdit,
  onSetCost,
  onCostAlreadySet,
}: {
  materials: Material[]
  mobile: boolean
  onEdit: (m: Material) => void
  onSetCost: (m: Material, cost: number) => Promise<void>
  onCostAlreadySet: () => void
}) {
  const canWrite = useCanWrite()
  if (materials.length === 0) return null
  return (
    <section
      aria-label={P.noCostMaterialsTitle(materials.length)}
      className="flex flex-col gap-2 rounded-[10px] border border-warn/40 bg-warn-soft px-3.5 py-3 text-[13px] leading-[21px]"
    >
      <b>{P.noCostMaterialsTitle(materials.length)}</b>
      <span className="text-xs text-text-2">{P.noCostMaterialsHelp}</span>
      <ul className="flex flex-col gap-2">
        {materials.map((m) => (
          <li key={m.id} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 rounded-lg border border-border bg-card p-2.5">
            <button
              type="button"
              disabled={!canWrite}
              onClick={() => onEdit(m)}
              className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md px-1.5 text-xs outline-none hover:bg-surface-2 focus-visible:ring-3 focus-visible:ring-ring/30"
            >
              <ItemName className="font-semibold">{m.name}</ItemName>
              {m.current_stock != null && m.current_stock > 0 && (
                <span className="text-text-3">{P.noCostMaterialStock(`${formatQuantity(m.current_stock)} ${unitLabel(m.unit)}`)}</span>
              )}
            </button>
            <WriteOnly>
              <div className="flex flex-wrap items-start gap-2">
                <SetCostField
                  compact
                  mobile={mobile}
                  item={{ kind: "material", id: m.id, name: m.name, type: m.type, unit: unitLabel(m.unit), current_stock: m.current_stock, costPer: m.cost_per }}
                  onSave={(cost) => onSetCost(m, cost)}
                  onAlreadySet={onCostAlreadySet}
                />
                {m.type === "STOCK" && (
                  <Link href={stocktakeMaterialHref(m.id)} className={cn(btnClass("outline", mobile ? "md" : "sm"), mobile && "h-11")}>
                    {P.setCostInStocktake}
                  </Link>
                )}
              </div>
            </WriteOnly>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function MaterialsTab({
  rows,
  noCost,
  mobile,
  onEdit,
  onDeactivate,
  onReactivate,
  onSetCost,
  onCostAlreadySet,
}: {
  rows: Material[]
  /** Active materials at cost 0 that hold stock or make a recipe «ناقص» (from all loaded rows, not the search). */
  noCost: Material[]
  mobile: boolean
  /** Opens the drawer, where the minimum stock is set. */
  onEdit: (m: Material) => void
  onDeactivate: (m: Material) => void
  onReactivate: (m: Material) => void
  /** «ثبت بها»: saves the cost (integer Rial); the caller updates the lists, so the material leaves the list above. */
  onSetCost: (m: Material, cost: number) => Promise<void>
  /** The cost turned out to be set already: refetch. */
  onCostAlreadySet: () => void
}) {
  const noCostList = (
    <NoCostMaterials materials={noCost} mobile={mobile} onEdit={onEdit} onSetCost={onSetCost} onCostAlreadySet={onCostAlreadySet} />
  )
  if (mobile) {
    return (
      <div className="flex flex-col gap-3">
        {noCostList}
        {rows.map((m) => {
          const active = m.is_active === 1
          return (
            <div key={m.id} className={cn(cardClass, "flex flex-col gap-2 px-3.5 py-3", !active && "opacity-55")}>
              <span className="flex items-center justify-between gap-2">
                <ItemName className="font-bold">{m.name}</ItemName>
                <span className="flex items-center gap-1">
                  <StockCell m={m} />
                  <WriteOnly>
                    <DropdownMenu dir="rtl">
                        <DropdownMenuTrigger asChild>
                          <Btn variant="ghost" className="size-11 px-0" aria-label={P.rowActions}>
                            <MoreHorizontal className="size-4" />
                          </Btn>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => onEdit(m)}>
                            <Pencil />
                            {P.edit}
                          </DropdownMenuItem>
                          {active ? (
                            <DropdownMenuItem onSelect={() => onDeactivate(m)} className="text-loss">
                              <Ban />
                              {P.deactivate}
                            </DropdownMenuItem>
                          ) : (
                            <DropdownMenuItem onSelect={() => onReactivate(m)}>
                              <RotateCcw />
                              {P.reactivate}
                            </DropdownMenuItem>
                          )}
                        </DropdownMenuContent>
                      </DropdownMenu>
                  </WriteOnly>
                </span>
              </span>
              <span className="flex items-center justify-between gap-2 text-xs">
                <span className="flex items-center gap-1.5">
                  <TypeBadge type={m.type} />
                  {m.category_id != null && <Chip className="h-auto min-h-6 whitespace-normal"><ItemName>{categoryPath(m)}</ItemName></Chip>}
                  <span className="text-text-3">{unitLabel(m.unit)}</span>
                </span>
                <UnitCost value={m.unit_cost} costPer={m.cost_per} unit={unitLabel(m.unit)} className="text-text-2" />
              </span>
              <span className="flex justify-end">
                <ActiveBadge active={active} />
              </span>
            </div>
          )
        })}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {noCostList}
      <section className={cn(cardClass, "overflow-hidden")}>
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-[13.5px]">
            <thead>
              <tr className="text-xs font-semibold text-text-3 [&>th]:h-10 [&>th]:border-b [&>th]:border-border [&>th]:bg-surface-2 [&>th]:px-3 2xl:[&>th]:px-4 [&>th]:text-start [&>th]:whitespace-nowrap">
                <th scope="col" className="w-full">
                  {P.colMatName}
                </th>
                <th scope="col">{P.colMatCategory}</th>
                <th scope="col">{P.colType}</th>
                <th scope="col">{P.colUnit}</th>
                <th scope="col">{P.colStock}</th>
                <th scope="col">{P.colUnitCost}</th>
                <th scope="col">{P.colValue}</th>
                <th scope="col">{P.colStatus}</th>
                <th scope="col" className="w-24">
                  <span className="sr-only">{P.colActions}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => {
                const active = m.is_active === 1
                const value = inventoryValue(m)
                return (
                  <tr
                    key={m.id}
                    className={cn(
                      "hover:[&>td]:bg-surface-2 [&>td]:h-[52px] [&>td]:border-b [&>td]:border-border [&>td]:px-3 2xl:[&>td]:px-4 [&>td]:whitespace-nowrap last:[&>td]:border-b-0",
                      !active && "opacity-55"
                    )}
                  >
                    <td className="font-bold"><ItemName fill>{m.name}</ItemName></td>
                    <td>{m.category_id != null ? <Chip><ItemName truncate className="max-w-[150px] 2xl:max-w-[220px]">{categoryPath(m)}</ItemName></Chip> : <span className="text-text-3">—</span>}</td>
                    <td>
                      <TypeBadge type={m.type} />
                    </td>
                    <td>{unitLabel(m.unit)}</td>
                    <td>
                      <StockCell m={m} />
                    </td>
                    <td>
                      <UnitCost value={m.unit_cost} costPer={m.cost_per} unit={unitLabel(m.unit)} />
                    </td>
                    <td className="text-text-2">{value == null ? "—" : <Money value={value} />}</td>
                    <td>
                      <ActiveBadge active={active} />
                    </td>
                    <td>
                      <span className="flex gap-1">
                      <WriteBtn variant="ghost" size="sm" className="size-8 px-0" aria-label={P.edit} onClick={() => onEdit(m)}>
                        <Pencil className="size-4" />
                      </WriteBtn>
                      {active ? (
                        <WriteBtn
                          variant="ghost"
                          size="sm"
                          className="size-8 px-0"
                          aria-label={P.deactivate}
                          onClick={() => onDeactivate(m)}
                        >
                          <Ban className="size-4" />
                        </WriteBtn>
                      ) : (
                        <WriteBtn
                          variant="ghost"
                          size="sm"
                          className="size-8 px-0"
                          aria-label={P.reactivate}
                          onClick={() => onReactivate(m)}
                        >
                          <RotateCcw className="size-4" />
                        </WriteBtn>
                      )}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
      <p className="text-xs text-text-3">{P.materialsFootnote}</p>
    </div>
  )
}
