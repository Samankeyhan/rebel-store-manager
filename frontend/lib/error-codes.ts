/**
 * Reading the backend's machine-readable errors, with no React and no API
 * calls, so `npm test` can run it. Every app error carries `code` (an
 * ErrorCode from db/errors.py, typed via lib/api-types.ts) and `details`;
 * screens decide what to show from those, never from the English message.
 * The details each code carries are listed on db/errors.py ErrorCode.
 */

import type { components } from "./api-types.ts"

export type ErrorCode = components["schemas"]["ErrorCode"]

/**
 * Every code the backend can send. `Record<ErrorCode, true>` makes the compiler fail when a code is added to
 * db/errors.py (and `npm run gen:api` run) without being listed here, so "known" cannot drift from the backend.
 */
export const ERROR_CODES: Record<ErrorCode, true> = {
  APP_ERROR: true,
  NOT_FOUND: true,
  VALIDATION_FAILED: true,
  CONFLICT: true,
  INSUFFICIENT_STOCK: true,
  MONTH_ALREADY_SETTLED: true,
  ORDER_NOT_PAID: true,
  ORDER_ALREADY_SETTLED: true,
  DATE_IN_FUTURE: true,
  PAYMENT_METHOD_INACTIVE: true,
  PAYMENT_METHOD_REQUIRED: true,
  PAYMENT_METHOD_NOT_FOUND: true,
  PAYMENT_METHOD_RULE_PENDING: true,
  PAYMENT_METHOD_DUPLICATE_NAME: true,
  SETTLEMENT_MONTH_NOT_ENDED: true,
  SETTLEMENT_NOTHING_PENDING: true,
  SETTLEMENT_RACED: true,
  SETTLEMENT_CONFLICT: true,
  SETTLEMENT_DATE_BEFORE_MONTH_END: true,
  SETTLEMENT_DATE_BEFORE_PAID: true,
  SETTLEMENT_WHOLE_MONTHS_ONLY: true,
  SETTLEMENT_ORDER_WRONG_METHOD: true,
  SETTLEMENT_NOT_MONTHLY: true,
  PERIOD_CLOSED: true,
  SHARE_SUM: true,
  SHARE_MONTH_PAST: true,
  SHARE_SET_NOT_DELETABLE: true,
  PARTNER_HAS_SHARE: true,
  PARTNER_MOVEMENT_FROM_PAYOUT: true,
  CLOSING_NOT_AFTER_LAST: true,
  CLOSING_NOT_LATEST: true,
  CLOSING_ALREADY_REOPENED: true,
  BANK_MONTH_NOT_ENDED: true,
  EXPENSE_FROM_LOAN: true,
  LOAN_HAS_PAYMENTS: true,
  LOAN_PRINCIPAL_EXCEEDED: true,
  LOAN_PAYMENT_BEFORE_RECEIVED: true,
  CATEGORY_IN_USE: true,
  CATEGORY_HAS_SUBCATEGORIES: true,
  CATEGORY_PARENT_INACTIVE: true,
  CATEGORY_DUPLICATE_NAME: true,
  PRODUCT_NO_RECIPE: true,
  PRODUCT_NO_UNIT_COST: true,
  COST_ALREADY_SET: true,
  COST_CHANGED: true,
  STOCKTAKE_AFTER_WASTE: true,
  MATERIAL_NO_UNIT_COST: true,
  SUPPLIER_NOT_FOUND: true,
  NAME_DUPLICATE: true,
  AMOUNT_TOO_LARGE: true,
  QUANTITY_NOT_WHOLE: true,
  QUANTITY_OUT_OF_RANGE: true,
  PAID_DATE_NOT_ALLOWED: true,
  PACKAGING_KIT_NOT_FOUND: true,
  PACKAGING_KIT_INACTIVE: true,
  STOCKTAKE_STALE: true,
  ORDER_ALREADY_VOIDED: true,
  ORDER_HAS_RETURN: true,
  ORDER_NOT_COMMITTED: true,
  STOCKTAKE_AFTER_SALE: true,
  VOID_REASON_REQUIRED: true,
  ORDER_BULK_NOT_ELIGIBLE: true,
  ORDER_EDIT_NOT_ALLOWED: true,
  ORDER_DUPLICATE_ITEM: true,
  RECIPE_CHANGED_SINCE_SALE: true,
  PRODUCT_INACTIVE: true,
  ORDER_RETURN_NOT_ALLOWED: true,
  SUPPLIER_REQUIRED_FOR_CREDIT: true,
  SUPPLIER_PAYMENT_EXCEEDS_DUE: true,
  SUPPLIER_PAYMENT_EXCEEDS_BALANCE: true,
  SUPPLIER_PAYMENT_SUPPLIER_MISMATCH: true,
  SUPPLIER_PAYMENT_ALLOCATION_MISMATCH: true,
  SUPPLIER_PAYMENT_BEFORE_PURCHASE: true,
  SUPPLIER_PAYMENT_NOT_FOUND: true,
  PURCHASE_NOT_FOUND: true,
  PURCHASE_DUPLICATE_ITEM: true,
  SERVICE_PURCHASE_NEEDS_TOTAL: true,
  PURCHASE_ALREADY_CANCELLED: true,
  PURCHASE_HAS_PAYMENTS: true,
  PURCHASE_STOCK_USED: true,
  STOCKTAKE_AFTER_PURCHASE: true,
  PURCHASE_COST_CHANGED_SINCE: true,
  PURCHASE_COST_HISTORY_UNKNOWN: true,
  PURCHASE_CORRECTION_BELOW_PAID: true,
  CONSIGNEE_INACTIVE: true,
  CONSIGNMENT_DUPLICATE_ITEM: true,
  CONSIGNMENT_ALREADY_CANCELLED: true,
  CONSIGNMENT_HAS_ACTIVITY: true,
  STOCKTAKE_AFTER_HANDOVER: true,
  CONSIGNMENT_LINE_MISMATCH: true,
  CONSIGNMENT_QUANTITY_EXCEEDS_OUT: true,
  CONSIGNMENT_DATE_BEFORE_HANDOVER: true,
  CONSIGNMENT_ORDER_LOCKED: true,
  CONSIGNMENT_SALE_HAS_PAYMENTS: true,
  CONSIGNEE_PAYMENT_EXCEEDS_BALANCE: true,
  CONSIGNEE_PAYMENT_EXCEEDS_DUE: true,
  CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH: true,
  CONSIGNEE_PAYMENT_ORDER_MISMATCH: true,
  CONSIGNEE_PAYMENT_BEFORE_SALE: true,
  ORDER_NOT_SHORT: true,
  ORDER_AWAITING_MATERIALS: true,
  ORDER_NOT_AWAITING: true,
  FULFIL_STOCK_SHORT: true,
  FULFIL_DATE_BEFORE_ORDER: true,
  STOCK_WANTED_BY_WAITING: true,
  ORDER_DISCOUNT_TOO_LARGE: true,
  DISCOUNT_REASON_NOT_FOUND: true,
  DISCOUNT_REASON_INACTIVE: true,
  BACKUP_FAILED: true,
  SAZITO_ORDER_CHANGED: true,
  SAZITO_ORDER_WRONG_STATE: true,
  SAZITO_ORDER_BLOCKED: true,
  SAZITO_LINK_REFUSED: true,
  SAZITO_NOT_CONNECTED: true,
  SAZITO_PULL_TOO_SOON: true,
  AUTH_REQUIRED: true,
  LOGIN_FAILED: true,
  LOGIN_LOCKED: true,
  ONE_TIME_PASSWORD_EXPIRED: true,
  NO_USERS_YET: true,
  PASSWORD_CHANGE_REQUIRED: true,
  ROLE_NOT_ALLOWED: true,
  CSRF_FAILED: true,
  SCREENS_OUTDATED: true,
  HOST_NOT_ALLOWED: true,
  USERNAME_TAKEN: true,
  USERNAME_INVALID: true,
  MOBILE_INVALID: true,
  PASSWORD_WEAK: true,
  PASSWORD_UNCHANGED: true,
  CURRENT_PASSWORD_WRONG: true,
  LAST_MANAGER: true,
}

/** APP_ERROR is the backend's catch-all (an unhandled 500 is sent as APP_ERROR "Internal error"): nobody expected it. */
const UNEXPECTED_CODES: readonly string[] = ["APP_ERROR"]

/**
 * Whether an error display shows «کد خطا: …» under its message. Only for what nobody planned for: a code the backend
 * does not know (the screens' own labels for a network failure, a timeout, an HTTP status or `UNKNOWN`), or the 500
 * catch-all. A known, expected refusal (PERIOD_CLOSED, VALIDATION_FAILED, a share that does not add up…) already has
 * its Persian message, and a code beside it only confuses.
 */
export function showsErrorCode(code: string | null | undefined): boolean {
  if (!code) return false
  if (UNEXPECTED_CODES.includes(code)) return true
  return !Object.hasOwn(ERROR_CODES, code)
}

/** The ApiError fields the classifiers read (lib/api.ts ApiError fits). */
export type CodedError = {
  status: number
  code?: ErrorCode | null
  field?: string | null
  details?: Record<string, unknown>
}

export function hasCode(e: CodedError, ...codes: ErrorCode[]): boolean {
  return e.code != null && codes.includes(e.code)
}

/** A numeric detail; null when missing or not a finite number. */
export function detailNum(e: CodedError, key: string): number | null {
  const v = e.details?.[key]
  return typeof v === "number" && Number.isFinite(v) ? v : null
}

/** A string detail; null when missing or not a string. */
export function detailStr(e: CodedError, key: string): string | null {
  const v = e.details?.[key]
  return typeof v === "string" ? v : null
}

/** The product a PRODUCT_NO_RECIPE / PRODUCT_NO_UNIT_COST refusal is about. */
export function refusedProductId(e: CodedError): number | null {
  return hasCode(e, "PRODUCT_NO_RECIPE", "PRODUCT_NO_UNIT_COST") ? detailNum(e, "product_id") : null
}

const NAME_DUPLICATE_CODES: ErrorCode[] = ["NAME_DUPLICATE", "CATEGORY_DUPLICATE_NAME", "PAYMENT_METHOD_DUPLICATE_NAME"]

/**
 * A create or rename refused because the name (or a spelling variant of it) is taken: 409 with
 * NAME_DUPLICATE, or the older category / payment-method code. details: `entity`, `existing_id`.
 */
export function isNameDuplicate(e: CodedError): boolean {
  return e.status === 409 && hasCode(e, ...NAME_DUPLICATE_CODES)
}

/** Which kind of record a name-duplicate refusal is about (`details.entity`); null if missing. */
export function duplicateEntity(e: CodedError): string | null {
  return isNameDuplicate(e) ? detailStr(e, "entity") : null
}

/** The id of the record that already has the name; null if unknown. */
export function duplicateExistingId(e: CodedError): number | null {
  return isNameDuplicate(e) ? detailNum(e, "existing_id") : null
}

/** An amount over the limit (db/constants.py MAX_MONEY; details `max`, `field` says which amount). MoneyInput stops at the same number, so only a stale client or a script gets here. */
export function isAmountTooLarge(e: CodedError): boolean {
  return e.status === 422 && hasCode(e, "AMOUNT_TOO_LARGE")
}

/** «ثبت بها» refused because the item already has a cost (409 COST_ALREADY_SET; details item_type, item_id, item_name, unit_cost). */
export function isCostAlreadySet(e: CodedError): boolean {
  return e.status === 409 && hasCode(e, "COST_ALREADY_SET")
}

/** «اصلاح بها» refused because the cost is no longer the one the dialog showed. */
export function isCostChanged(e: CodedError): boolean {
  return e.status === 409 && hasCode(e, "COST_CHANGED")
}

/** A quantity that is not a whole number, or outside its range (details `min`, `max`: the bound crossed). */
export function isQuantityRefusal(e: CodedError): boolean {
  return e.status === 422 && hasCode(e, "QUANTITY_NOT_WHOLE", "QUANTITY_OUT_OF_RANGE")
}

export type StaleItem = { itemType: string; itemId: number; itemName: string; expected: number; actual: number }

/** The items of a STOCKTAKE_STALE refusal (409): their live stock is not what the count was made against. */
export function staleItems(e: CodedError): StaleItem[] {
  if (e.status !== 409 || !hasCode(e, "STOCKTAKE_STALE")) return []
  const items = e.details?.items
  if (!Array.isArray(items)) return []
  return items.flatMap((raw): StaleItem[] => {
    const i = raw as Record<string, unknown>
    return typeof i.item_type === "string" && typeof i.item_id === "number" && typeof i.item_name === "string" &&
      typeof i.expected === "number" && typeof i.actual === "number"
      ? [{ itemType: i.item_type, itemId: i.item_id, itemName: i.item_name, expected: i.expected, actual: i.actual }]
      : []
  })
}

/** The row index an `items.<index>.<field>` error field points at, and which field; null for any other field. */
export function itemErrorTarget(field: string | null | undefined): { index: number; field: string } | null {
  const match = /^items\.(\d+)\.(\w+)$/.exec(field ?? "")
  return match ? { index: Number(match[1]), field: match[2] } : null
}

/** The reason of a BACKUP_FAILED refusal (500): disk_full | locked | integrity | folder | unknown; null for any other error. */
export function backupFailureReason(e: CodedError): string | null {
  return hasCode(e, "BACKUP_FAILED") ? (detailStr(e, "reason") ?? "unknown") : null
}
