"use client"

import * as React from "react"
import { ItemName } from "@/components/common/item-name"
import { Pencil } from "lucide-react"
import { Money } from "@/components/common/money"
import { Help, cardClass } from "@/components/record-sale/primitives"
import type { BankMonth, MoneyPositionRow } from "@/lib/api"
import { formatMoney } from "@/lib/money"
import { cn } from "@/lib/utils"
import { C, monthTitle } from "./copy"
import { WriteBtn } from "@/components/common/write-only"

/** A figure with its sign written out (+ or −): the change and its parts are differences, not totals. */
function Signed({ value, className }: { value: number; className?: string }) {
  return (
    <span className={cn(value < 0 && "text-loss", className)}>
      <Money value={value} plus />
    </span>
  )
}

function Line({ label, help, children, strong }: { label: string; help?: string; children: React.ReactNode; strong?: boolean }) {
  return (
    <div className="flex flex-col gap-0.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className={cn("text-[13px]", strong ? "font-bold text-heading" : "text-text-2")}>{label}</span>
        <span className={cn("text-[13px]", strong && "font-bold text-heading")}>{children}</span>
      </div>
      {help && <Help>{help}</Help>}
    </div>
  )
}

/** A month without a bank balance: nothing to compute, one button. */
export function MissingMonthRow({ month, onEnter, mobile }: { month: BankMonth; onEnter: () => void; mobile: boolean }) {
  return (
    <section className={cn(cardClass, "flex flex-wrap items-center justify-between gap-3 px-4 py-3.5")}>
      <div className="flex flex-col gap-0.5">
        <h3 className="text-sm font-bold text-heading">{monthTitle(month)}</h3>
        <span className="text-xs text-text-3">{C.notEntered}</span>
      </div>
      <WriteBtn variant="primary" size={mobile ? "lg" : "md"} className={mobile ? "w-full" : undefined} onClick={onEnter}>
        {C.enter}
      </WriteBtn>
    </section>
  )
}

/** One saved month: has / owes / worth, then the change since the previous saved month and what explains it. */
export function PositionCard({
  row,
  onEdit,
  mobile,
}: {
  row: MoneyPositionRow
  onEdit: () => void
  mobile: boolean
}) {
  const change = row.change
  return (
    <section className={cn(cardClass, "flex flex-col")}>
      <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 className="text-base font-bold text-heading">{monthTitle(row)}</h3>
          <span className="text-xs text-text-3">{C.untilDay(row.balance_day)}</span>
          {row.note && (
            <span dir="auto" className="text-xs text-text-2">
              <ItemName>{row.note}</ItemName>
            </span>
          )}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <div className="flex flex-col items-end">
            <span className="text-[11px] text-text-3">{C.worth}</span>
            <Money value={row.worth} className={cn("text-lg font-bold", row.worth < 0 ? "text-loss" : "text-heading")} />
          </div>
          <WriteBtn size="sm" onClick={onEdit} aria-label={`${C.edit}: ${monthTitle(row)}`}>
            <Pencil className="size-3.5" aria-hidden />
            {C.edit}
          </WriteBtn>
        </div>
      </div>

      <div className={cn("grid gap-5 px-4 py-4", mobile ? "grid-cols-1" : "grid-cols-2")}>
        <div className="flex flex-col gap-2.5">
          <h4 className="text-[13px] font-bold text-heading">{C.has}</h4>
          <Line label={C.bank}>
            <Money value={row.bank_balance} />
          </Line>
          <Line label={C.toCome} help={C.toComeHelp}>
            <Money value={row.to_come_cash} />
          </Line>
          <Line
            label={C.stock}
            help={C.stockParts(formatMoney(row.stock_products_at_cost), formatMoney(row.stock_materials_at_cost))}
          >
            <Money value={row.stock_at_cost} />
          </Line>
          <Line label={C.goodsOut}>
            <Money value={row.goods_out_at_cost} />
          </Line>
          {row.loan_deposits_held > 0 && (
            <Line label={C.loanDeposit}>
              <Money value={row.loan_deposits_held} />
            </Line>
          )}
          <Line label={C.has} strong>
            <Money value={row.has} />
          </Line>
          {row.to_come_unknown_cash > 0 && <Help>{C.toComeUnknown(formatMoney(row.to_come_unknown_cash))}</Help>}
        </div>
        <div className="flex flex-col gap-2.5">
          <h4 className="text-[13px] font-bold text-heading">{C.owes}</h4>
          <Line label={C.payables}>
            <Money value={row.payables} />
          </Line>
          <Line label={C.advances}>
            <Money value={row.advances} />
          </Line>
          {row.loan_principal_owed > 0 && (
            <Line label={C.loanOwed}>
              <Money value={row.loan_principal_owed} />
            </Line>
          )}
          <Line label={C.owes} strong>
            <Money value={row.owes} />
          </Line>
        </div>
      </div>

      <div className="flex flex-col gap-2.5 border-t border-border bg-surface-2 px-4 py-4">
        {change === null ? (
          <p className="text-[13px] text-text-3">{C.firstMonth}</p>
        ) : (
          <>
            <div className="flex items-baseline justify-between gap-3">
              <h4 className="text-[13px] font-bold text-heading">{C.changeTitle(change.previous_balance_day)}</h4>
              <Signed value={change.change} className="text-[15px] font-bold" />
            </div>
            <p className="text-xs font-semibold text-text-2">{C.explainTitle}</p>
            <div className="flex flex-col gap-2">
              <Line label={C.accrual}>
                <Signed value={change.accrual_net_profit} />
              </Line>
              <Line label={C.settlementDiff}>
                <Signed value={change.settlement_differences} />
              </Line>
              <Line label={C.withdrawn}>
                <Signed value={-change.withdrawn} />
              </Line>
              <Line label={C.deposited}>
                <Signed value={change.deposited} />
              </Line>
              <Line label={C.expected} strong>
                <Signed value={change.expected} />
              </Line>
              <Line label={C.unexplained} help={C.unexplainedHelp} strong>
                <Signed value={change.unexplained} />
              </Line>
              {(change.loan_received > 0 || change.loan_principal_repaid > 0 || change.loan_interest_and_fees > 0) && (
                <div className="flex flex-col gap-2 rounded-[10px] bg-card px-3 py-2.5">
                  {change.loan_received > 0 && (
                    <Line label={C.loanReceived}>
                      <Money value={change.loan_received} />
                    </Line>
                  )}
                  {change.loan_principal_repaid > 0 && (
                    <Line label={C.loanRepaid}>
                      <Money value={change.loan_principal_repaid} />
                    </Line>
                  )}
                  {change.loan_interest_and_fees > 0 && (
                    <Line label={C.loanInterest}>
                      <Money value={change.loan_interest_and_fees} />
                    </Line>
                  )}
                  <Help>{C.loanNoEffect}</Help>
                </div>
              )}
            </div>
            <p className="rounded-[10px] bg-card px-3 py-2.5 text-[13px] font-semibold text-heading">
              {change.withdrawn_over_profit > 0
                ? C.summaryOver(formatMoney(change.withdrawn_over_profit))
                : change.withdrawn_over_profit < 0
                  ? C.summaryUnder(formatMoney(-change.withdrawn_over_profit))
                  : C.summaryEven}
            </p>
          </>
        )}
      </div>
    </section>
  )
}
