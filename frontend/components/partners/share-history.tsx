"use client"

import * as React from "react"
import { Trash2 } from "lucide-react"
import { Collapsible } from "@/components/common/collapsible"
import { cardClass } from "@/components/record-sale/primitives"
import type { ShareSets } from "@/lib/api"
import { bpText } from "@/lib/partners"
import { cn } from "@/lib/utils"
import { S } from "./copy"
import { ConfirmDialog, monthName } from "./shared"
import { WriteBtn } from "@/components/common/write-only"

/** Every share set, newest first; a current or future change can be deleted. */
export function ShareHistory({ shares, onDelete }: { shares: ShareSets; onDelete: (id: number) => void }) {
  const [deleting, setDeleting] = React.useState<ShareSets["sets"][number] | null>(null)
  if (shares.sets.length === 0) return null
  return (
    <Collapsible label={S.historyTitle} buttonClassName="min-h-11">
      <ul className="flex flex-col gap-2 pt-2">
        {[...shares.sets].reverse().map((s) => (
          <li key={s.id} className={cn(cardClass, "flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-[13px]")}>
            <b className="text-heading">{S.historyFrom(monthName(s))}</b>
            {s.lines.map((l) => (
              <span key={l.partner_id} dir="auto" className="text-text-2">
                {l.partner_name}: {S.percent(bpText(l.basis_points))}
              </span>
            ))}
            {s.deletable === 1 && (
              <WriteBtn variant="ghost" size="sm" className="ms-auto" onClick={() => setDeleting(s)}>
                <Trash2 className="size-3.5" aria-hidden />
                {S.deleteSet}
              </WriteBtn>
            )}
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={deleting != null}
        title={S.deleteSet}
        confirmLabel={S.confirmDelete}
        busy={false}
        error={null}
        onConfirm={() => {
          if (deleting) onDelete(deleting.id)
          setDeleting(null)
        }}
        onClose={() => setDeleting(null)}
      >
        {deleting && <b>{S.historyFrom(monthName(deleting))}</b>}
        <p>{S.deleteSetBody}</p>
      </ConfirmDialog>
    </Collapsible>
  )
}
