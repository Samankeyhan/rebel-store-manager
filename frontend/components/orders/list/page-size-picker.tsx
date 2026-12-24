"use client"

import { Segment } from "@/components/common/segment"
import { PAGE_SIZES, readPageSize } from "@/lib/page-size"
import { toPersianDigits } from "@/lib/persian-numbers"
import { L } from "../copy"

const OPTIONS = PAGE_SIZES.map((size) => [String(size), toPersianDigits(size)] as const)

/** How many orders a page (desktop) or a «load more» step (mobile) shows. */
export function PageSizePicker({ value, onChange, mobile }: { value: number; onChange: (size: number) => void; mobile?: boolean }) {
  return (
    <div className="flex items-center justify-center gap-2 text-[13px] text-text-3">
      <span aria-hidden>{L.pageSizeLabel}</span>
      <Segment
        value={String(value)}
        options={OPTIONS}
        onChange={(v) => onChange(readPageSize(v))}
        label={L.pageSizeLabel}
        mobile={mobile}
      />
    </div>
  )
}
