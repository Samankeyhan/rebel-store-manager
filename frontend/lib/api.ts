/**
 * Typed client for the FastAPI backend. Types come from lib/api-types.ts,
 * generated from the backend's OpenAPI schema — regenerate with
 * `npm run gen:api` after any api/schemas change; never hand-edit it.
 *
 * The app is a static export, so every call happens in the browser
 * (client components only).
 */

import { apiBase, apiUrl } from "@/lib/api-base"
import type { components } from "@/lib/api-types"
import type { ErrorCode } from "@/lib/error-codes"
import { refusalMessage } from "@/lib/refusal-text"
import { waitingBody, waitingStatus } from "@/lib/awaiting"
import { setNavCount } from "@/lib/nav-counts"
import { askForLogin, csrfHeaders, currentUser, getSession, setSession, writeIsForbidden, type Me } from "@/lib/session"
import { askBeforeTaking, TAKE_HEADER, type WantedOrder } from "@/lib/take-waiting"

export type Schemas = components["schemas"]
export type Catalog = Schemas["CatalogOut"]

export const API_URL = apiBase(process.env.NEXT_PUBLIC_API_URL)

/**
 * A failed API call. `type` is the backend error class (NotFoundError,
 * ValidationError, InsufficientStockError, ConflictError, AppError),
 * "RequestValidationError" for request-shape 422s (bad body or query; same envelope, `details.errors`),
 * or "NetworkError" when the backend couldn't be reached at all.
 * Screens branch on `code` (lib/error-codes.ts) and `details`, never on
 * `message`; `code` is null for FastAPI's own 422s, other HTTP errors and
 * NetworkError.
 */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly type: string,
    readonly field: string | null = null,
    readonly details: Record<string, unknown> = {},
    readonly code: ErrorCode | null = null
  ) {
    super(message)
    this.name = "ApiError"
  }
}

type AppErrorBody = Schemas["ErrorEnvelope"]
type FastApiErrorBody = {
  detail: string | { loc: (string | number)[]; msg: string }[]
}

function toApiError(status: number, body: unknown): ApiError {
  if (body && typeof body === "object" && "error" in body) {
    const e = (body as AppErrorBody).error
    // A known refusal carries its Persian text from here on; the screens show `message` where they have no wording of their own.
    return new ApiError(refusalMessage(e.code, e.details, e.message), status, e.type, e.field ?? null, e.details ?? {}, e.code)
  }
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as FastApiErrorBody).detail
    if (typeof detail === "string") {
      return new ApiError(detail, status, "HTTPError")
    }
    const first = detail[0]
    // loc is e.g. ["body", "items", 0, "unit_price"]; drop the "body" prefix.
    const field = first ? first.loc.slice(1).join(".") || null : null
    return new ApiError(
      first?.msg ?? "Invalid request",
      status,
      "RequestValidationError",
      field,
      { errors: detail }
    )
  }
  return new ApiError(`HTTP ${status}`, status, "HTTPError")
}

/** The waiting orders of a STOCK_WANTED_BY_WAITING refusal; null for any other error. */
const wantedOrders = (e: unknown) =>
  e instanceof ApiError && e.code === "STOCK_WANTED_BY_WAITING" ? (e.details.orders as WantedOrder[]) : null

/**
 * Every call. A write refused because older waiting orders need the stock asks first (lib/take-waiting.ts); `waiting` is
 * the same write saved as waiting for materials, where the path has one.
 */
export async function apiFetch<T>(path: string, init?: RequestInit, waiting?: () => Promise<T>): Promise<T> {
  if ((init?.method ?? "GET") === "GET") return send<T>(path, init)
  return askBeforeTaking(
    (take) => send<T>(path, take ? { ...init, headers: { ...init?.headers, [TAKE_HEADER]: "1" } } : init),
    wantedOrders,
    waiting
  )
}

/**
 * After a refusal of the login layer: true when the call may be sent once more. The session ended: the box over the page asks
 * for the password, and what is typed on the page stays. Another tab logged in: this one takes over its token, or reloads when
 * it is somebody else. The role or the password changed: the screens are told.
 */
async function recovered(error: ApiError, path: string): Promise<boolean> {
  if (path.startsWith("/auth/login") || currentUser() == null) return false
  if (error.code === "AUTH_REQUIRED") return askForLogin()
  if (error.code === "CSRF_FAILED") return refreshSession()
  if (error.code === "ROLE_NOT_ALLOWED" || error.code === "PASSWORD_CHANGE_REQUIRED") await refreshSession()
  return false
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const writes = (init?.method ?? "GET") !== "GET"
  if (writes && writeIsForbidden(path))
    throw new ApiError(refusalMessage("ROLE_NOT_ALLOWED", {}, ""), 403, "NotAllowedError", null, {}, "ROLE_NOT_ALLOWED")
  try {
    return await sendOnce<T>(path, init, writes)
  } catch (e) {
    if (e instanceof ApiError && (await recovered(e, path))) return sendOnce<T>(path, init, writes)
    throw e
  }
}

async function sendOnce<T>(path: string, init: RequestInit | undefined, writes: boolean): Promise<T> {
  let res: Response
  try {
    res = await fetch(apiUrl(API_URL, path), {
      ...init,
      credentials: "include", // the development server is another origin
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(writes ? csrfHeaders() : {}),
        ...init?.headers,
      },
    })
  } catch {
    throw new ApiError(
      `Backend not reachable at ${API_URL}`,
      0,
      "NetworkError"
    )
  }

  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw toApiError(res.status, body)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// --- Login, the own account and the users (api/routers/auth.py) ---

export type { Me }
export type User = Schemas["UserOut"]

/** Ask the server who is logged in and tell the whole app. Never throws. */
export async function loadSession(): Promise<void> {
  try {
    setSession({ status: "ready", me: await sendOnce<Me>("/auth/me", undefined, false) })
  } catch (e) {
    if (e instanceof ApiError && e.code === "AUTH_REQUIRED") setSession({ status: "anonymous", noUsers: e.details.no_users === true })
    else setSession({ status: "error" })
  }
}

/** The same while the app is open: true when it is still the same user. Somebody else: the page starts again for them. */
async function refreshSession(): Promise<boolean> {
  const before = currentUser()?.user.id
  let me: Me
  try {
    me = await sendOnce<Me>("/auth/me", undefined, false)
  } catch {
    return false
  }
  if (me.user.id !== before) {
    window.location.reload()
    return new Promise(() => {}) // the page is going away
  }
  setSession({ status: "ready", me })
  return true
}

/** 401 LOGIN_FAILED or ONE_TIME_PASSWORD_EXPIRED, 429 LOGIN_LOCKED (`retry_after_seconds`), 409 NO_USERS_YET. */
export async function login(username: string, password: string): Promise<Me> {
  const me = await apiFetch<Me>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) })
  setSession({ status: "ready", me })
  return me
}

export async function logout(): Promise<void> {
  try {
    await sendOnce<void>("/auth/logout", { method: "POST" }, true)
  } catch (e) {
    if (!(e instanceof ApiError && e.code === "AUTH_REQUIRED")) throw e // already logged out is fine
  }
  setSession({ status: "anonymous", noUsers: false })
}

/** The own password; every other session of this user ends. */
export async function changePassword(currentPassword: string, newPassword: string): Promise<Me> {
  const body = JSON.stringify({ current_password: currentPassword, new_password: newPassword })
  const me = await apiFetch<Me>("/auth/password", { method: "POST", body })
  setSession({ status: "ready", me })
  return me
}

/** The own mobile number; null or blank clears it. */
export async function updateMyMobile(mobile: string | null): Promise<Me> {
  const me = await apiFetch<Me>("/auth/me", { method: "PATCH", body: JSON.stringify({ mobile }) })
  setSession({ status: "ready", me })
  return me
}

export function listUsers(): Promise<User[]> {
  return apiFetch<User[]>("/users")
}

export type OneTimePassword = Schemas["OneTimePasswordOut"]

/** The one-time password in the answer is shown once; nobody can read it again. */
export function createUser(body: Schemas["UserCreate"]): Promise<OneTimePassword> {
  return apiFetch<OneTimePassword>("/users", { method: "POST", body: JSON.stringify(body) })
}

/** Only the fields sent change. 409 LAST_MANAGER for the last active «مدیر». A change of one's own row counts at once. */
export async function updateUser(userId: number, patch: Schemas["UserUpdate"]): Promise<User> {
  const user = await apiFetch<User>(`/users/${userId}`, { method: "PATCH", body: JSON.stringify(patch) })
  if (getSession().status === "ready" && currentUser()?.user.id === userId) await refreshSession()
  return user
}

export function resetUserPassword(userId: number): Promise<OneTimePassword> {
  return apiFetch<OneTimePassword>(`/users/${userId}/reset-password`, { method: "POST" })
}

export function getCatalog(): Promise<Catalog> {
  return apiFetch<Catalog>("/catalog")
}

export type OrderCreate = Schemas["OrderCreate"]
export type OrderDetail = Schemas["OrderDetailOut"]
export type Recipe = Schemas["RecipeOut"]

export function createOrder(body: OrderCreate): Promise<OrderDetail> {
  const post = (b: OrderCreate) => ({ method: "POST", body: JSON.stringify(b) })
  // A sale that can wait («ثبت در انتظار متریال»): not a draft, not one that already waits.
  const waiting =
    !body.awaiting_materials && waitingStatus(body.status ?? "COMPLETED") != null
      ? () => apiFetch<OrderDetail>("/orders", post(waitingBody({ ...body, status: body.status ?? "COMPLETED" })))
      : undefined
  return apiFetch<OrderDetail>("/orders", post(body), waiting)
}

export function getRecipe(productId: number): Promise<Recipe> {
  return apiFetch<Recipe>(`/products/${productId}/recipe`)
}

/** Direct link to the invoice PDF; the backend sends it as an attachment. */
export function handoverSheetUrl(consignmentId: number): string {
  return apiUrl(API_URL, `/consignments/${consignmentId}/sheet.pdf`)
}

export function invoicePdfUrl(orderId: number): string {
  return apiUrl(API_URL, `/orders/${orderId}/invoice.pdf`)
}

export type OrderListItem = Schemas["OrderListItemOut"]

export type OrderListParams = {
  channel?: string | null
  status?: string | null
  start_date?: string | null
  end_date?: string | null
  /** Orders paid with this method. */
  payment_method_id?: string | null
  /** "pending": paid, has a method, not yet settled; "settled": in a settlement. */
  settlement_state?: "pending" | "settled" | null
  /** VOIDED orders are left out unless asked (or status is "VOIDED"). */
  include_voided?: boolean
  /** Only the orders waiting for materials (accounting-rules section 25). */
  awaiting?: boolean
}

export function listOrders(params: OrderListParams = {}): Promise<OrderListItem[]> {
  const qs = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value) qs.set(key, value === true ? "true" : String(value))
  }
  const query = qs.toString()
  return apiFetch<OrderListItem[]>(`/orders${query ? `?${query}` : ""}`)
}

export function getOrder(orderId: number): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/orders/${orderId}`)
}

/**
 * Forward move only: DRAFT → PENDING/PAID/COMPLETED, PENDING → PAID/COMPLETED,
 * PAID → COMPLETED. `paidDate` only when the order becomes paid (from DRAFT or
 * PENDING); omitted, the server stores today. Any other move with a paid date is a 422.
 */
export function changeOrderStatus(orderId: number, status: string, paidDate?: string | null): Promise<OrderDetail> {
  const post = (b: Record<string, unknown>) => ({ method: "POST", body: JSON.stringify(paidDate ? { ...b, paid_date: paidDate } : b) })
  // Only a draft takes stock here, so only a draft can be refused and made final as waiting (COMPLETED waits as PAID).
  const waiting = () =>
    apiFetch<OrderDetail>(`/orders/${orderId}/status`, post({ status: waitingStatus(status), awaiting_materials: true }))
  return apiFetch<OrderDetail>(`/orders/${orderId}/status`, post({ status }), waitingStatus(status) ? waiting : undefined)
}

/**
 * PATCH /orders/{id}/paid-date: move a paid, unsettled order's payment day.
 * 409 if the order is unpaid or settled, or the day falls in a month its
 * method has already settled; 422 (field "paid_date") for a future day.
 */
export function setOrderPaidDate(orderId: number, paidDate: string): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/orders/${orderId}/paid-date`, {
    method: "PATCH",
    body: JSON.stringify({ paid_date: paidDate }),
  })
}

/** Cancel (from DRAFT/PENDING/PAID) or refund (from PAID/COMPLETED). */
export function returnOrder(
  orderId: number,
  status: "CANCELLED" | "REFUNDED",
  reason: string | null
): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/orders/${orderId}/return`, {
    method: "POST",
    body: JSON.stringify({ status, reason }),
  })
}

export type VoidPreview = Schemas["VoidPreviewOut"]

/** What voiding the order would put back and take out of the figures, and every rule that refuses it now. */
export function getVoidPreview(orderId: number): Promise<VoidPreview> {
  return apiFetch<VoidPreview>(`/orders/${orderId}/void-preview`)
}

export type ReturnPreview = Schemas["ReturnPreviewOut"]

/**
 * What cancelling (CANCELLED) or refunding (REFUNDED) the order would put back to stock, from the same open lots the
 * write reads, and every rule that refuses it now (`blockers`).
 */
export function getReturnPreview(orderId: number, status: "CANCELLED" | "REFUNDED"): Promise<ReturnPreview> {
  return apiFetch<ReturnPreview>(`/orders/${orderId}/return-preview?status=${status}`)
}

/** Void a sale entered by mistake (reason required): 409 with a void-preview code, 422 VOID_REASON_REQUIRED. */
export function voidOrder(orderId: number, reason: string): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/orders/${orderId}/void`, { method: "POST", body: JSON.stringify({ reason }) })
}

export type OrderEditPreview = Schemas["OrderEditPreviewOut"]
export type OrderEditBody = Schemas["OrderEdit"]

/** Read-only: what the light edit would change (each field, the figures before → after) and every refusal (`blockers`). */
export function getEditPreview(orderId: number, body: OrderEditBody): Promise<OrderEditPreview> {
  return apiFetch<OrderEditPreview>(`/orders/${orderId}/edit-preview`, { method: "POST", body: JSON.stringify(body) })
}

/** «ویرایش سفارش»: change the sent fields in place (accounting-rules section 20, "Light edit"). */
/** `canWait`: the order is PENDING or PAID (and unsettled), so the edit may be saved as waiting for materials. */
export function editOrder(orderId: number, body: OrderEditBody, canWait = false): Promise<OrderDetail> {
  const patch = (b: Record<string, unknown>) => ({ method: "PATCH", body: JSON.stringify(b) })
  // Waiting has no postage yet: it is the estimate of the day the order is fulfilled.
  const waiting = () => {
    const rest: Record<string, unknown> = { ...body }
    delete rest.postage_cost
    return apiFetch<OrderDetail>(`/orders/${orderId}`, patch({ ...rest, awaiting_materials: true }))
  }
  return apiFetch<OrderDetail>(`/orders/${orderId}`, patch(body), canWait ? waiting : undefined)
}

export type OrderBulkStatusResult = Schemas["OrderBulkStatusOut"]

/**
 * PAID → COMPLETED for several orders in one call, one transaction and one audit operation (all or nothing):
 * 409 ORDER_BULK_NOT_ELIGIBLE when any is not PAID (details.ineligible), 404 for an unknown id.
 */
export function bulkUpdateOrderStatus(body: Schemas["OrderBulkStatus"]): Promise<OrderBulkStatusResult> {
  return apiFetch<OrderBulkStatusResult>("/orders/bulk-status", { method: "POST", body: JSON.stringify(body) })
}

// --- Orders waiting for materials («در انتظار متریال», accounting-rules section 25) ---

export type StockCheckBody = Schemas["StockCheckIn"]
export type StockCheck = Schemas["StockCheckOut"]
export type StockShortage = Schemas["StockShortageOut"]

/** Read-only: the sale form's lines and kit against the stock (`short` 1 = something is short). Writes nothing. */
export function stockCheck(body: StockCheckBody): Promise<StockCheck> {
  return apiFetch<StockCheck>("/orders/stock-check", { method: "POST", body: JSON.stringify(body) })
}

export type AwaitingList = Schemas["AwaitingOut"]
export type AwaitingOrder = Schemas["AwaitingOrderOut"]

/** The orders waiting for materials, oldest first, with `fifo_fulfillable` (can be sent, going oldest first). Its count is the menu's too. */
export async function getAwaiting(): Promise<AwaitingList> {
  const list = await apiFetch<AwaitingList>("/orders/awaiting")
  setNavCount("awaiting", list.summary.count)
  return list
}

// --- The web shop's orders («از سازیتو» on the orders page, «سازیتو» in settings; accounting-rules section 29) ---

export type SazitoStatus = Schemas["SazitoStatusOut"]
export type SazitoRow = Schemas["SazitoOrderRowOut"]
export type SazitoOrder = Schemas["SazitoOrderOut"]
export type SazitoDraft = Schemas["DraftOut"]
export type SazitoIssue = Schemas["IssueOut"]
export type SazitoVariant = Schemas["VariantOut"]
export type SazitoCode = Schemas["DiscountCodeOut"]
export type SazitoPaymentType = Schemas["PaymentTypeOut"]
export type SazitoView = "new" | "attention" | "confirmed" | "ignored"

const counted = (status: SazitoStatus): SazitoStatus => {
  setNavCount("sazito", status.new_count + status.attention_count)
  return status
}

/** The connection and how many orders wait; its count (new and changed ones) is the menu's too. */
export async function getSazitoStatus(): Promise<SazitoStatus> {
  return counted(await apiFetch<SazitoStatus>("/sazito/status"))
}

/** «دریافت الآن»: starts a read and answers at once (`running` 1). 409 SAZITO_NOT_CONNECTED, SAZITO_PULL_TOO_SOON. */
export async function pullSazito(): Promise<SazitoStatus> {
  return counted(await apiFetch<SazitoStatus>("/sazito/pull", { method: "POST" }))
}

/** Only the fields present change. `import_from` is a local "YYYY-MM-DD HH:MM". */
export async function updateSazitoSettings(patch: Schemas["SazitoSettingsUpdate"]): Promise<SazitoStatus> {
  return counted(await apiFetch<SazitoStatus>("/sazito/settings", { method: "PATCH", body: JSON.stringify(patch) }))
}

export function listSazitoOrders(view: SazitoView): Promise<SazitoRow[]> {
  return apiFetch<SazitoRow[]>(`/sazito/orders?view=${view}`)
}

export function getSazitoOrder(id: number): Promise<SazitoOrder> {
  return apiFetch<SazitoOrder>(`/sazito/orders/${id}`)
}

/** Records the sale; `order_id` of the answer is the new order. `waits`: it was saved as waiting for materials, as asked or as
 * chosen in the question about the stock that older waiting orders need. */
export async function confirmSazitoOrder(id: number, body: Schemas["SazitoConfirm"]): Promise<{ order: SazitoOrder; waits: boolean }> {
  let waits = body.awaiting_materials === true
  const post = (b: Schemas["SazitoConfirm"]) => ({ method: "POST", body: JSON.stringify(b) })
  const waiting = body.awaiting_materials
    ? undefined
    : async () => {
        const saved = await apiFetch<SazitoOrder>(`/sazito/orders/${id}/confirm`, post({ ...body, awaiting_materials: true }))
        waits = true
        return saved
      }
  const order = await apiFetch<SazitoOrder>(`/sazito/orders/${id}/confirm`, post(body), waiting)
  return { order, waits }
}

/** It is the order typed by hand as `orderId`: no second sale. 409 SAZITO_LINK_REFUSED. */
export function linkSazitoOrder(id: number, fingerprint: string, orderId: number): Promise<SazitoOrder> {
  return apiFetch<SazitoOrder>(`/sazito/orders/${id}/link`, { method: "POST", body: JSON.stringify({ fingerprint, order_id: orderId }) })
}

export function ignoreSazitoOrder(id: number, fingerprint: string, reason: string): Promise<SazitoOrder> {
  return apiFetch<SazitoOrder>(`/sazito/orders/${id}/ignore`, { method: "POST", body: JSON.stringify({ fingerprint, reason }) })
}

/** An ignored order, or one whose sale was voided, waits again. */
export function putBackSazitoOrder(id: number, fingerprint: string): Promise<SazitoOrder> {
  return apiFetch<SazitoOrder>(`/sazito/orders/${id}/put-back`, { method: "POST", body: JSON.stringify({ fingerprint }) })
}

/** «بررسی شد»: the change on Sazito was dealt with. */
export function markSazitoHandled(id: number, fingerprint: string): Promise<SazitoOrder> {
  return apiFetch<SazitoOrder>(`/sazito/orders/${id}/mark-handled`, { method: "POST", body: JSON.stringify({ fingerprint }) })
}

export function listSazitoVariants(): Promise<SazitoVariant[]> {
  return apiFetch<SazitoVariant[]>("/sazito/variants")
}

/** The product one Sazito product is here; null takes the choice back. */
export function setSazitoVariant(variantId: number, productId: number | null): Promise<SazitoVariant[]> {
  const body = { choices: [{ variant_id: variantId, product_id: productId }] }
  return apiFetch<SazitoVariant[]>("/sazito/variants", { method: "PUT", body: JSON.stringify(body) })
}

export function listSazitoCodes(): Promise<SazitoCode[]> {
  return apiFetch<SazitoCode[]>("/sazito/discount-codes")
}

export function setSazitoCode(code: string, reasonId: number | null): Promise<SazitoCode[]> {
  return apiFetch<SazitoCode[]>("/sazito/discount-codes", { method: "PUT", body: JSON.stringify({ code, reason_id: reasonId }) })
}

export function listSazitoPaymentTypes(): Promise<SazitoPaymentType[]> {
  return apiFetch<SazitoPaymentType[]>("/sazito/payment-types")
}

export function setSazitoPaymentType(code: string, methodId: number | null): Promise<SazitoPaymentType[]> {
  const body = { code, payment_method_id: methodId }
  return apiFetch<SazitoPaymentType[]>("/sazito/payment-types", { method: "PUT", body: JSON.stringify(body) })
}

export type ShoppingList = Schemas["ShoppingListOut"]
export type ShoppingItem = Schemas["ShoppingItemOut"]

/** What the waiting orders need together minus the stock: `to_buy` and `to_min` per item. */
export function getShoppingList(): Promise<ShoppingList> {
  return apiFetch<ShoppingList>("/orders/awaiting/shopping-list")
}

export type FulfilBody = Schemas["FulfilIn"]
export type FulfilPreview = Schemas["FulfilPreviewOut"]
export type FulfilResult = Schemas["FulfilOut"]

/** What «ساخت و ارسال» would do (the real commit rolled back) and every refusal (`blockers`). Writes nothing. */
export function previewFulfil(body: FulfilBody): Promise<FulfilPreview> {
  return apiFetch<FulfilPreview>("/orders/fulfil-preview", { method: "POST", body: JSON.stringify(body) })
}

/** «ساخت و ارسال»: takes the stock of the waiting orders as a normal sale does; all or nothing. */
export function fulfilOrders(body: FulfilBody): Promise<FulfilResult> {
  return apiFetch<FulfilResult>("/orders/fulfil", { method: "POST", body: JSON.stringify(body) })
}

export type Settings = Schemas["SettingsOut"]

export function getSettings(): Promise<Settings> {
  return apiFetch<Settings>("/settings")
}

/**
 * The global settings the UI edits. `timezone` is a valid backend key too but
 * deliberately left out: changing it re-buckets every stored date (see
 * components/settings/general-card.tsx).
 */
export type GlobalSettingKey = "default_shipping_charge" | "postage_estimate_window" | "default_postage_estimate"

/** PUT /settings/{key}: 422 (field "value") for a negative amount or a window < 1. Returns all settings. */
export function updateSetting(key: GlobalSettingKey, value: number): Promise<Settings> {
  return apiFetch<Settings>(`/settings/${key}`, { method: "PUT", body: JSON.stringify({ value }) })
}

/**
 * PUT /settings/display_currency: "TOMAN" or "RIAL" (422, field "value", for
 * anything else). Display only — every amount stays integer Rial on the wire.
 */
export function updateDisplayCurrency(value: Settings["display_currency"]): Promise<Settings> {
  return apiFetch<Settings>("/settings/display_currency", { method: "PUT", body: JSON.stringify({ value }) })
}

export type Product = Schemas["ProductOut"]
export type Material = Schemas["MaterialOut"]
export type ProductCreate = Schemas["ProductCreate"]
export type MaterialCreate = Schemas["MaterialCreate"]
export type MaterialUpdate = Schemas["MaterialUpdate"]

/** All products, including inactive ones (/catalog only has active). */
export function listProducts(activeOnly = false): Promise<Product[]> {
  return apiFetch<Product[]>(`/products?active_only=${activeOnly}`)
}

export function listMaterials(activeOnly = false): Promise<Material[]> {
  return apiFetch<Material[]>(`/materials?active_only=${activeOnly}`)
}

export function createProduct(body: ProductCreate): Promise<Product> {
  return apiFetch<Product>("/products", { method: "POST", body: JSON.stringify(body) })
}

/** Omitted prices are left unchanged. */
export function updateProductPrices(
  productId: number,
  prices: { retail_price?: number; wholesale_price?: number }
): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/prices`, {
    method: "PATCH",
    body: JSON.stringify(prices),
  })
}

/** Turning made-to-order on needs a recipe: 422 with field "made_to_order" otherwise. */
export function setMadeToOrder(productId: number, madeToOrder: boolean): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/made-to-order`, {
    method: "POST",
    body: JSON.stringify({ made_to_order: madeToOrder }),
  })
}

/** «ثبت بها»: a product with no cost gets one (integer Rial). Refused with COST_ALREADY_SET (409) when it has one. */
export function setProductCost(productId: number, unitCost: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/cost`, { method: "POST", body: JSON.stringify({ unit_cost: unitCost }) })
}

/** «اصلاح بها»: replaces the current cost; `expected` is the cost the dialog showed (409 COST_CHANGED). */
export function correctProductCost(productId: number, unitCost: number, expected: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/cost-correction`, {
    method: "POST",
    body: JSON.stringify({ unit_cost: unitCost, expected_unit_cost: expected }),
  })
}

export function deactivateProduct(productId: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/deactivate`, { method: "POST" })
}

export function createMaterial(body: MaterialCreate): Promise<Material> {
  return apiFetch<Material>("/materials", { method: "POST", body: JSON.stringify(body) })
}

/**
 * Only min_stock is editable: omitted = unchanged, null = no minimum. 422 with
 * field "min_stock" for a negative value or a minimum on a SERVICE material.
 */
/** The name only; history is linked by id and an invoice printed again shows the new name. */
export function renameProduct(productId: number, name: string): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}`, { method: "PATCH", body: JSON.stringify({ name }) })
}

export function renameKit(kitId: number, name: string): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}`, { method: "PATCH", body: JSON.stringify({ name }) })
}

export function updateMaterial(materialId: number, body: MaterialUpdate): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** «ثبت بها»: a material at cost 0 gets its cost (integer Rial). Refused with COST_ALREADY_SET (409) when it has one. */
export function setMaterialCost(materialId: number, unitCost: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}/cost`, { method: "POST", body: JSON.stringify({ unit_cost: unitCost }) })
}

/** «اصلاح بها»: as `correctProductCost`, for a STOCK or SERVICE material. */
export function correctMaterialCost(materialId: number, unitCost: number, expected: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}/cost-correction`, {
    method: "POST",
    body: JSON.stringify({ unit_cost: unitCost, expected_unit_cost: expected }),
  })
}

/**
 * Low-stock materials (backend rule: active STOCK at stock 0, or at or below
 * its own min_stock), most urgent first. Empty when nothing is low.
 */
export function listLowStockMaterials(): Promise<Material[]> {
  return apiFetch<Material[]>("/materials/low-stock")
}

export function deactivateMaterial(materialId: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}/deactivate`, { method: "POST" })
}

export function reactivateProduct(productId: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/reactivate`, { method: "POST" })
}

export function reactivateMaterial(materialId: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}/reactivate`, { method: "POST" })
}

export type Category = Schemas["CategoryOut"]
export type CategoryTree = Schemas["CategoryTreeOut"]
export type CategoryKind = "PRODUCT" | "MATERIAL"

/** Top-level categories of one kind, each with its subcategories. */
export function listCategoryTree(kind: CategoryKind, activeOnly = false): Promise<CategoryTree[]> {
  return apiFetch<CategoryTree[]>(`/categories/tree?kind=${kind}&active_only=${activeOnly}`)
}

export type CategoryCreate = Schemas["CategoryCreate"]

/**
 * 409 ConflictError when a sibling (active or not) has the name; 422 with
 * field "name" when blank, field "parent_id" for a parent that is missing,
 * a subcategory, of the other kind, or inactive.
 */
export function createCategory(body: CategoryCreate): Promise<Category> {
  return apiFetch<Category>("/categories", { method: "POST", body: JSON.stringify(body) })
}

/** Same name refusals as createCategory. */
export function renameCategory(categoryId: number, name: string): Promise<Category> {
  return apiFetch<Category>(`/categories/${categoryId}`, { method: "PATCH", body: JSON.stringify({ name }) })
}

/**
 * 409 ConflictError while any product/material (inactive ones too) uses it,
 * or while it has active subcategories. The item count is only in the
 * message; details is empty.
 */
export function deactivateCategory(categoryId: number): Promise<Category> {
  return apiFetch<Category>(`/categories/${categoryId}/deactivate`, { method: "POST" })
}

/** 409 ConflictError for a subcategory whose parent is inactive. */
export function reactivateCategory(categoryId: number): Promise<Category> {
  return apiFetch<Category>(`/categories/${categoryId}/reactivate`, { method: "POST" })
}

/** 422 with field "category_id" if the category isn't assignable (wrong kind, inactive, has subcategories). */
export function setProductCategory(productId: number, categoryId: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}/category`, {
    method: "PATCH",
    body: JSON.stringify({ category_id: categoryId }),
  })
}

export function setMaterialCategory(materialId: number, categoryId: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}/category`, {
    method: "PATCH",
    body: JSON.stringify({ category_id: categoryId }),
  })
}

export function getProduct(productId: number): Promise<Product> {
  return apiFetch<Product>(`/products/${productId}`)
}

export function getMaterial(materialId: number): Promise<Material> {
  return apiFetch<Material>(`/materials/${materialId}`)
}

// ------------------------------------------------------------ production

export type ProductionBatchListItem = Schemas["ProductionBatchListOut"]
export type ProductionBatchDetail = Schemas["ProductionBatchDetailOut"]
export type ProductionCreate = Schemas["ProductionCreate"]

/** Newest first. */
export function listProduction(productId?: number): Promise<ProductionBatchListItem[]> {
  return apiFetch<ProductionBatchListItem[]>(
    productId == null ? "/production" : `/production?product_id=${productId}`
  )
}

export function getProductionBatch(batchId: number): Promise<ProductionBatchDetail> {
  return apiFetch<ProductionBatchDetail>(`/production/${batchId}`)
}

/**
 * Runs a batch. 422 when the product has no recipe; 409
 * (InsufficientStockError: details.item_name / needed / available) when a
 * STOCK material is short.
 */
export function runProduction(body: ProductionCreate): Promise<ProductionBatchDetail> {
  return apiFetch<ProductionBatchDetail>("/production", { method: "POST", body: JSON.stringify(body) })
}

// ------------------------------------------------------------ recipes

export type RecipeItemCreate = Schemas["RecipeItemCreate"]

/** Each recipe write returns the whole updated recipe. 409 if the material is already on it. */
export function addRecipeItem(productId: number, body: RecipeItemCreate): Promise<Recipe> {
  return apiFetch<Recipe>(`/products/${productId}/recipe/items`, {
    method: "POST",
    body: JSON.stringify(body),
  })
}

export function updateRecipeItem(
  productId: number,
  materialId: number,
  body: { quantity_needed: number; cost_basis?: string }
): Promise<Recipe> {
  return apiFetch<Recipe>(`/products/${productId}/recipe/items/${materialId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  })
}

export function removeRecipeItem(productId: number, materialId: number): Promise<Recipe> {
  return apiFetch<Recipe>(`/products/${productId}/recipe/items/${materialId}`, { method: "DELETE" })
}

// ------------------------------------------------------------ purchases

/** A purchase invoice: one supplier bill with its `lines` (`total` = Σ line totals). */
export type Purchase = Schemas["PurchaseOut"]
export type PurchaseLine = Schemas["PurchaseLineOut"]
/** One purchase with `payments` (the supplier payments that paid it). */
export type PurchaseDetail = Schemas["PurchaseDetailOut"]
export type PurchasePayment = Schemas["PurchasePaymentOut"]
export type PurchasePaymentIn = Schemas["PurchasePaymentIn"]
/** db/supplier_payments.py METHODS. */
export type SupplierPaymentMethod = NonNullable<PurchasePaymentIn["method"]>
export type PaymentStatus = Purchase["payment_status"]
export type PurchaseCreate = Schemas["PurchaseCreate"]
export type PurchaseLineIn = Schemas["PurchaseLineIn"]
export type Supplier = Schemas["SupplierOut"]

export type PurchaseFilters = {
  supplierId?: number | null
  from?: string | null
  to?: string | null
  /** Invoices with a line of this type (MATERIAL = STOCK materials). */
  itemType?: "MATERIAL" | "SERVICE" | "PRODUCT" | null
  /** Also the CANCELLED invoices (left out by default). */
  includeCancelled?: boolean
}

function purchaseQuery(f: PurchaseFilters): string {
  const qs = new URLSearchParams()
  if (f.supplierId != null) qs.set("supplier_id", String(f.supplierId))
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  if (f.itemType) qs.set("item_type", f.itemType)
  if (f.includeCancelled) qs.set("include_cancelled", "true")
  const s = qs.toString()
  return s ? `?${s}` : ""
}

/** Purchase invoices, newest first, each with its lines. */
export function listPurchases(f: PurchaseFilters = {}): Promise<Purchase[]> {
  return apiFetch<Purchase[]>(`/purchases${purchaseQuery(f)}`)
}

export function getPurchase(id: number): Promise<PurchaseDetail> {
  return apiFetch<PurchaseDetail>(`/purchases/${id}`)
}

/**
 * One supplier invoice with one or more lines (STOCK materials, services, products). `payment` (FULL / NONE /
 * PARTIAL, on the invoice total; omitted = FULL): NONE and PARTIAL need a supplier (422 SUPPLIER_REQUIRED_FOR_CREDIT).
 * A refusal of one line names it in `field` (`lines.N.total_paid`). The response is the invoice (each line's own
 * unit_cost), not the items' new weighted averages — re-fetch the items for that. A deleted supplier is a 404.
 */
export function createPurchase(body: PurchaseCreate): Promise<PurchaseDetail> {
  return apiFetch<PurchaseDetail>("/purchases", { method: "POST", body: JSON.stringify(body) })
}

export type PurchaseUpdate = Schemas["PurchaseUpdate"]
export type PurchaseCancelPreview = Schemas["PurchaseCancelPreviewOut"]
export type PurchaseCancelLine = Schemas["PurchaseCancelLineOut"]
export type PurchaseCorrection = Schemas["PurchaseCorrection"]

/** Only the fields sent change (supplier, day, note). Payments wholly on this invoice follow a new supplier, and the
 * one made with it follows the day; a shared payment refuses a supplier change (409 PURCHASE_HAS_PAYMENTS). */
export function updatePurchase(id: number, patch: PurchaseUpdate): Promise<PurchaseDetail> {
  return apiFetch<PurchaseDetail>(`/purchases/${id}`, { method: "PATCH", body: JSON.stringify(patch) })
}

/** Read-only: each line's stock and cost after a cancel, the payments that would go, and every refusal (`blockers`). */
export function getCancelPreview(id: number): Promise<PurchaseCancelPreview> {
  return apiFetch<PurchaseCancelPreview>(`/purchases/${id}/cancel-preview`)
}

/** Cancels the whole invoice. `withPayments` only after the owner's tick; 409 with the preview's codes. */
export function cancelPurchase(id: number, reason: string, withPayments: boolean): Promise<PurchaseDetail> {
  return apiFetch<PurchaseDetail>(`/purchases/${id}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason, with_payments: withPayments }),
  })
}

/** Cancels the invoice and records the right one in its place (one operation); returns the new invoice. Its payment
 * choice is on the remainder after what was already paid. */
export function correctPurchase(id: number, body: PurchaseCorrection): Promise<PurchaseDetail> {
  return apiFetch<PurchaseDetail>(`/purchases/${id}/correct`, { method: "POST", body: JSON.stringify(body) })
}

// ------------------------------------------------------------ supplier payables

export type SupplierPayment = Schemas["SupplierPaymentOut"]
export type SupplierPaymentCreate = Schemas["SupplierPaymentCreate"]
export type SupplierPaymentUpdate = Schemas["SupplierPaymentUpdate"]
export type Payables = Schemas["PayablesOut"]
export type PayablesSupplier = Schemas["PayablesSupplierOut"]
export type OpenPurchase = Schemas["OpenPurchaseOut"]
export type AllocationIn = Schemas["AllocationIn"]
export type AllocationPlan = Schemas["AllocationPlanOut"]

/** Newest first, each with its allocations; dates are local days on payment_date. */
export function listSupplierPayments(f: { supplierId?: number | null; from?: string | null; to?: string | null } = {}): Promise<SupplierPayment[]> {
  return apiFetch<SupplierPayment[]>(`/supplier-payments${purchaseQuery(f)}`)
}

/** `allocations` must add up to `amount`; omitted = oldest unpaid purchases first. Never more than is owed (409). */
export function createSupplierPayment(body: SupplierPaymentCreate): Promise<SupplierPayment> {
  return apiFetch<SupplierPayment>("/supplier-payments", { method: "POST", body: JSON.stringify(body) })
}

/** Only date, method, reference and note change. */
export function updateSupplierPayment(paymentId: number, patch: SupplierPaymentUpdate): Promise<SupplierPayment> {
  return apiFetch<SupplierPayment>(`/supplier-payments/${paymentId}`, { method: "PATCH", body: JSON.stringify(patch) })
}

/** Hard delete with its allocations (the audit log keeps them). */
export function deleteSupplierPayment(paymentId: number): Promise<void> {
  return apiFetch<void>(`/supplier-payments/${paymentId}`, { method: "DELETE" })
}

/** Suppliers still owed something, largest debt first, with their open purchases (oldest first). */
export function getPayables(): Promise<Payables> {
  return apiFetch<Payables>("/payables")
}

/** How `amount` (integer Rial) would be split oldest first; 409 SUPPLIER_PAYMENT_EXCEEDS_BALANCE above the balance. */
export function getAllocationPreview(supplierId: number | null, amount: number): Promise<AllocationPlan[]> {
  const qs = new URLSearchParams({ amount: String(amount) })
  if (supplierId != null) qs.set("supplier_id", String(supplierId))
  return apiFetch<AllocationPlan[]>(`/payables/allocation-preview?${qs}`)
}

export type Adjustment = Schemas["AdjustmentOut"]
export type AdjustmentCreate = Schemas["AdjustmentCreate"]
export type ServiceWasteCreate = Schemas["ServiceWasteCreate"]
export type WasteUpdate = Schemas["WasteUpdate"]
export type AdjustmentReason = "WASTE" | "ADJUSTMENT"
export type AdjustmentItemType = "PRODUCT" | "MATERIAL"

export type AdjustmentFilters = {
  itemType?: AdjustmentItemType | null
  reason?: AdjustmentReason | null
  from?: string | null
  to?: string | null
}

/** WASTE and ADJUSTMENT movements only, newest first. No item filter server-side. */
export function listAdjustments(f: AdjustmentFilters = {}): Promise<Adjustment[]> {
  const qs = new URLSearchParams()
  if (f.itemType) qs.set("item_type", f.itemType)
  if (f.reason) qs.set("reason", f.reason)
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  const s = qs.toString()
  return apiFetch<Adjustment[]>(`/adjustments${s ? `?${s}` : ""}`)
}

/**
 * Returns the movement only — re-fetch the item for its new stock/cost.
 * 409 InsufficientStockError (details.item_name / needed / available) when a
 * decrease would take stock below zero; 422 with field quantity_change
 * (zero, fractional product, non-negative WASTE) or unit_cost (only on a
 * positive ADJUSTMENT); 422 without a field for an inactive item or a
 * SERVICE material; 404 for an unknown item.
 */
export function createAdjustment(body: AdjustmentCreate): Promise<Adjustment> {
  return apiFetch<Adjustment>("/adjustments", { method: "POST", body: JSON.stringify(body) })
}

/**
 * Waste of a SERVICE material (a failed print job): a WASTE movement valued at `unit_cost` (omitted = the material's
 * cost), no stock change. 422 MATERIAL_NO_UNIT_COST (details material_id, material_name) when the material has no cost
 * yet; 422 DATE_IN_FUTURE (field movement_date); 422 field quantity / unit_cost; 404 for an unknown material.
 */
export function createServiceWaste(body: ServiceWasteCreate): Promise<Adjustment> {
  return apiFetch<Adjustment>("/adjustments/service-waste", { method: "POST", body: JSON.stringify(body) })
}

export type IntegrityStatus = Schemas["IntegrityStatusOut"]

/** The result of the check made after the app started ("pending" until it has run). */
export function getIntegrityStatus(): Promise<IntegrityStatus> {
  return apiFetch<IntegrityStatus>("/integrity-status")
}

/** Change a waste entry; a note alone is accepted even on a closed day or after a stocktake. */
export function updateWaste(movementId: number, body: WasteUpdate): Promise<Adjustment> {
  return apiFetch<Adjustment>(`/adjustments/${movementId}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** Undo a waste entry: it is removed and its stock returns. */
export function undoWaste(movementId: number): Promise<void> {
  return apiFetch<void>(`/adjustments/${movementId}`, { method: "DELETE" })
}

export type StocktakeRequest = Schemas["StocktakeRequest"]
export type StocktakeItem = Schemas["StocktakeItem"]
export type StocktakeResult = Schemas["StocktakeResult"]
export type StocktakeCorrection = Schemas["StocktakeCorrection"]

/**
 * What applying a count would do (corrections, the cost used, the value), writing nothing. Errors as
 * applyStocktake: the `field` of a 422 is `items.<index>.counted | unit_cost | item_id`.
 */
export function previewStocktake(body: StocktakeRequest): Promise<StocktakeResult> {
  return apiFetch<StocktakeResult>("/stocktake/preview", { method: "POST", body: JSON.stringify(body) })
}

/**
 * Applies a count: one ADJUSTMENT movement per differing item, all or nothing. 409 STOCKTAKE_STALE
 * (details.items) when an item's live stock is not the `system_quantity` sent; 422 PRODUCT_NO_UNIT_COST
 * (field items.N.unit_cost) for a gain on an item with no cost; 422 QUANTITY_NOT_WHOLE / QUANTITY_OUT_OF_RANGE
 * (field items.N.counted); 404 for an unknown item.
 */
export function applyStocktake(body: StocktakeRequest): Promise<StocktakeResult> {
  return apiFetch<StocktakeResult>("/stocktake", { method: "POST", body: JSON.stringify(body) })
}

export type BackupsOut = Schemas["BackupsOut"]
export type BackupItem = Schemas["BackupItem"]
export type BackupCreated = Schemas["BackupCreated"]

/** The backups folder of the served database: path, how many are kept, the last outcome and the newest ten. */
export function getBackups(): Promise<BackupsOut> {
  return apiFetch<BackupsOut>("/backups")
}

/** Back the database up now. A failure is 500 BACKUP_FAILED with details.reason (disk_full | locked | integrity | folder | unknown). */
export function createBackup(): Promise<BackupCreated> {
  return apiFetch<BackupCreated>("/backups", { method: "POST" })
}

export function listSuppliers(): Promise<Supplier[]> {
  return apiFetch<Supplier[]>("/suppliers")
}

export type SupplierCreate = Schemas["SupplierCreate"]
export type SupplierUpdate = Schemas["SupplierUpdate"]

/** 422 (field "name") for an empty name. */
export function createSupplier(body: SupplierCreate): Promise<Supplier> {
  return apiFetch<Supplier>("/suppliers", { method: "POST", body: JSON.stringify(body) })
}

/** Only the fields present change; null clears an optional field (name can't be null). */
export function updateSupplier(supplierId: number, body: SupplierUpdate): Promise<Supplier> {
  return apiFetch<Supplier>(`/suppliers/${supplierId}`, { method: "PATCH", body: JSON.stringify(body) })
}

// ------------------------------------------------------------ settings (channels)

export type ChannelSettings = Schemas["ChannelSettingsOut"]

/** Only the fields sent change; default_packaging_kit_id: null clears the default kit. */
export function updateChannelSettings(
  channel: string,
  patch: {
    default_packaging_kit_id?: number | null
    default_payment_method_id?: number | null
    applies_shipping_charge?: number
    applies_postage?: number
  }
): Promise<ChannelSettings> {
  return apiFetch<ChannelSettings>(`/settings/channels/${channel}`, { method: "PATCH", body: JSON.stringify(patch) })
}

// ------------------------------------------------------------ packaging

export type Kit = Schemas["KitOut"]
export type KitDetail = Schemas["KitDetailOut"]

/** Name and status only — cost and items come from getKit. */
export function listKits(activeOnly = false): Promise<Kit[]> {
  return apiFetch<Kit[]>(`/packaging/kits?active_only=${activeOnly}`)
}

export function getKit(kitId: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}`)
}

export function createKit(name: string): Promise<KitDetail> {
  return apiFetch<KitDetail>("/packaging/kits", { method: "POST", body: JSON.stringify({ name }) })
}

/** STOCK materials only; 409 if the material is already in the kit. Returns the whole kit. */
export function addKitItem(kitId: number, materialId: number, quantity: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}/items`, {
    method: "POST",
    body: JSON.stringify({ material_id: materialId, quantity }),
  })
}

export function updateKitItem(kitId: number, materialId: number, quantity: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}/items/${materialId}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  })
}

export function removeKitItem(kitId: number, materialId: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}/items/${materialId}`, { method: "DELETE" })
}

export function deactivateKit(kitId: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}/deactivate`, { method: "POST" })
}

export function reactivateKit(kitId: number): Promise<KitDetail> {
  return apiFetch<KitDetail>(`/packaging/kits/${kitId}/reactivate`, { method: "POST" })
}

// ------------------------------------------------------------ postage

export type PostageBatch = Schemas["PostageBatchOut"]
export type PostageEstimate = Schemas["PostageEstimateOut"]
export type PostageBatchCreate = Schemas["PostageBatchCreate"]

/** Newest first: paid_date DESC, id DESC — the same order the estimate uses. */
export function listPostageBatches(): Promise<PostageBatch[]> {
  return apiFetch<PostageBatch[]>("/postage/batches")
}

export function getPostageEstimate(): Promise<PostageEstimate> {
  return apiFetch<PostageEstimate>("/postage/estimate")
}

export function createPostageBatch(body: PostageBatchCreate): Promise<PostageBatch> {
  return apiFetch<PostageBatch>("/postage/batches", { method: "POST", body: JSON.stringify(body) })
}

export type PostageBatchUpdate = Schemas["PostageBatchUpdate"]

/** Only the fields present change; `notes: null` clears them. */
export function updatePostageBatch(id: number, body: PostageBatchUpdate): Promise<PostageBatch> {
  return apiFetch<PostageBatch>(`/postage/batches/${id}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** Hard delete (204). 409 PERIOD_ALREADY_DISTRIBUTED on a closed day. */
export function deletePostageBatch(id: number): Promise<void> {
  return apiFetch<void>(`/postage/batches/${id}`, { method: "DELETE" })
}

// ------------------------------------------------------------ expenses

export type Expense = Schemas["ExpenseOut"]
export type ExpenseCreate = Schemas["ExpenseCreate"]
export type ExpenseCategory = Schemas["ExpenseCategoryOut"]
export type ExpenseBreakdown = Schemas["ExpenseBreakdownOut"]

export type ExpenseFilters = { categoryId?: number | null; from?: string | null; to?: string | null }

/** Newest first: expense_date DESC, id DESC. No text search server-side. */
export function listExpenses(f: ExpenseFilters = {}): Promise<Expense[]> {
  const qs = new URLSearchParams()
  if (f.categoryId != null) qs.set("category_id", String(f.categoryId))
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  const s = qs.toString()
  return apiFetch<Expense[]>(`/expenses${s ? `?${s}` : ""}`)
}

/**
 * 404 for an unknown category (an inactive one is accepted); 422 with field
 * amount for a negative amount. A zero amount and a future date are accepted.
 */
export function createExpense(body: ExpenseCreate): Promise<Expense> {
  return apiFetch<Expense>("/expenses", { method: "POST", body: JSON.stringify(body) })
}

export type ExpenseUpdate = Schemas["ExpenseUpdate"]

/** Only the fields present change; `description: null` clears it. */
export function updateExpense(id: number, body: ExpenseUpdate): Promise<Expense> {
  return apiFetch<Expense>(`/expenses/${id}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** Hard delete (204). 409 PERIOD_ALREADY_DISTRIBUTED on a closed day. */
export function deleteExpense(id: number): Promise<void> {
  return apiFetch<void>(`/expenses/${id}`, { method: "DELETE" })
}

/** Ordered by name. There is no rename / deactivate / reactivate endpoint. */
export function listExpenseCategories(activeOnly = true): Promise<ExpenseCategory[]> {
  return apiFetch<ExpenseCategory[]>(`/expense-categories?active_only=${activeOnly}`)
}

/** 409 ConflictError when the name exists (active or not); 422 field name when blank. */
export function createExpenseCategory(name: string): Promise<ExpenseCategory> {
  return apiFetch<ExpenseCategory>("/expense-categories", { method: "POST", body: JSON.stringify({ name }) })
}

/** Per-category totals for a range, largest first. No category filter. */
export function getExpenseBreakdown(f: { from?: string | null; to?: string | null } = {}): Promise<ExpenseBreakdown[]> {
  const qs = new URLSearchParams()
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  const s = qs.toString()
  return apiFetch<ExpenseBreakdown[]>(`/reports/expenses${s ? `?${s}` : ""}`)
}

// ------------------------------------------------------------ reports

export type ProfitAndLoss = Schemas["ProfitAndLossOut"]
export type RevenueSummary = Schemas["RevenueSummaryOut"]
export type ChannelBreakdown = Schemas["ChannelBreakdownOut"]
export type ShippingSummary = Schemas["ShippingSummaryOut"]

/**
 * Whole local days, both ends inclusive (accounting-rules §1). A missing end
 * is not sent, so `{}` means all time (the backend leaves that bound open).
 */
export type DateRangeParams = { from?: string | null; to?: string | null }

function reportUrl(path: string, r: DateRangeParams): string {
  const qs = new URLSearchParams()
  if (r.from) qs.set("start_date", r.from)
  if (r.to) qs.set("end_date", r.to)
  const s = qs.toString()
  return s ? `${path}?${s}` : path
}

export function getProfitAndLoss(r: DateRangeParams): Promise<ProfitAndLoss> {
  return apiFetch<ProfitAndLoss>(reportUrl("/reports/profit-and-loss", r))
}

/** PENDING/PAID/COMPLETED orders only: count, Σ revenue, Σ per-order profit. */
export function getRevenueSummary(r: DateRangeParams): Promise<RevenueSummary> {
  return apiFetch<RevenueSummary>(reportUrl("/reports/revenue-summary", r))
}

/** Revenue-eligible orders per channel; channels with no orders are omitted. */
export function getChannelBreakdown(r: DateRangeParams): Promise<ChannelBreakdown[]> {
  return apiFetch<ChannelBreakdown[]>(reportUrl("/reports/channels", r))
}

export type ProductPerformance = Schemas["ProductPerformanceOut"]

/** Products sold on revenue-eligible orders in range (unsold ones are omitted), profit highest first. */
export function getProductPerformance(r: DateRangeParams): Promise<ProductPerformance[]> {
  return apiFetch<ProductPerformance[]>(reportUrl("/reports/products", r))
}

export type DiscountReport = Schemas["DiscountReportOut"]

/** The discounts of the P&L's orders by reason and Jalali month (accounting-rules §9). */
export function getDiscountReport(r: DateRangeParams): Promise<DiscountReport> {
  return apiFetch<DiscountReport>(reportUrl("/reports/discounts", r))
}

export type ProfitAndLossComparison = Schemas["ProfitAndLossComparisonOut"]

/** The period's P&L next to the previous period's; `previous` null (all time) = no comparison. */
export function getProfitAndLossComparison(r: DateRangeParams): Promise<ProfitAndLossComparison> {
  return apiFetch<ProfitAndLossComparison>(reportUrl("/reports/profit-and-loss/comparison", r))
}

export type CashProfit = Schemas["CashProfitOut"]
export type CashProfitMonths = Schemas["CashProfitMonthsOut"]

/** Distributable profit on a cash basis for the period, with its bridge to the P&L (accounting-rules §9). */
export function getCashProfit(r: DateRangeParams): Promise<CashProfit> {
  return apiFetch<CashProfit>(reportUrl("/reports/cash-profit", r))
}

/** The same month by month from the start, with payouts and what is still available; not tied to the period. */
export function getCashProfitMonths(): Promise<CashProfitMonths> {
  return apiFetch<CashProfitMonths>("/reports/cash-profit/months")
}

export type MoneyToCome = Schemas["MoneyToComeOut"]
export type Reconciliation = Schemas["ReconciliationOut"]

const asOfQuery = (asOf: string | null) => (asOf ? `?${new URLSearchParams({ as_of: asOf })}` : "")

/** The money not yet received as of a day (null = today), with the profit it brings (accounting-rules §9). */
export function getMoneyToCome(asOf: string | null): Promise<MoneyToCome> {
  return apiFetch<MoneyToCome>(`/reports/money-to-come${asOfQuery(asOf)}`)
}

/** Accrual net profit = distributable + still to come − settlement differences, as of a day (null = today). */
export function getReconciliation(asOf: string | null): Promise<Reconciliation> {
  return apiFetch<Reconciliation>(`/reports/reconciliation${asOfQuery(asOf)}`)
}

export type BankBalances = Schemas["BankBalancesOut"]
export type BankMonth = Schemas["BankMonthOut"]
export type BankBalance = Schemas["BankBalanceOut"]
export type MissingBankMonth = Schemas["MissingBankMonthOut"]
export type MoneyPosition = Schemas["MoneyPositionOut"]
export type MoneyPositionRow = Schemas["MoneyPositionRowOut"]

/** Every ended month with its bank balance (or none), and the month that has just ended if it has none (accounting-rules §26). */
export function getBankBalances(): Promise<BankBalances> {
  return apiFetch<BankBalances>("/bank-balances")
}

/** Saves (or changes) the bank balance of an ended month; `amount` is integer Rial. Refused for a month that has not ended. */
export function saveBankBalance(jalaliYear: number, jalaliMonth: number, amount: number, note: string | null): Promise<BankBalance> {
  return apiFetch<BankBalance>(`/bank-balances/${jalaliYear}/${jalaliMonth}`, {
    method: "PUT",
    body: JSON.stringify({ amount, note }),
  })
}

/** What the business has, owes and is worth at the end of each month with a bank balance, and how worth moved. */
export function getMoneyPosition(): Promise<MoneyPosition> {
  return apiFetch<MoneyPosition>("/reports/money-position")
}

export type Loan = Schemas["LoanOut"]
export type LoanSummary = Schemas["LoanSummaryOut"]
export type LoanScheduleRow = Schemas["LoanScheduleRowOut"]
export type LoanPayment = Schemas["LoanPaymentOut"]
export type LoanPreview = Schemas["LoanPreviewOut"]
export type LoanDue = Schemas["DueSoonOut"]
export type LoanPaymentSuggestion = Schemas["PaymentSuggestOut"]
export type LoanCreateBody = Schemas["LoanCreate"]
export type LoanUpdateBody = Schemas["LoanUpdate"]
export type LoanPaymentBody = Schemas["PaymentCreate"]
export type LoanPaymentUpdateBody = Schemas["PaymentUpdate"]
export type LoanPreviewBody = Schemas["LoanPreviewIn"]

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) })

/** Loans with what was paid, what is still owed and the next installment (accounting-rules §27). */
export const getLoans = (): Promise<LoanSummary[]> => apiFetch<LoanSummary[]>("/loans")
export const getLoan = (id: number): Promise<Loan> => apiFetch<Loan>(`/loans/${id}`)
/** Installments overdue or due within 3 days (the dashboard reminder). */
export const getLoansDue = (): Promise<LoanDue[]> => apiFetch<LoanDue[]>("/loans/due-soon")
/** Read-only: what the terms mean (received into the bank, total interest, schedule). All money is integer Rial. */
export const previewLoan = (body: LoanPreviewBody): Promise<LoanPreview> => apiFetch<LoanPreview>("/loans/preview", json("POST", body))
export const createLoan = (body: LoanCreateBody): Promise<Loan> => apiFetch<Loan>("/loans", json("POST", body))
export const updateLoan = (id: number, body: LoanUpdateBody): Promise<Loan> => apiFetch<Loan>(`/loans/${id}`, json("PATCH", body))
export const deleteLoan = (id: number): Promise<void> => apiFetch<void>(`/loans/${id}`, { method: "DELETE" })
/** `day` null undoes the release. */
export const releaseLoanDeposit = (id: number, day: string | null): Promise<Loan> =>
  apiFetch<Loan>(`/loans/${id}/release-deposit`, json("POST", { day }))
export const suggestLoanPayment = (
  id: number,
  body: { kind: "INSTALLMENT" | "EXTRA"; amount?: number | null; payment_day?: string | null }
): Promise<LoanPaymentSuggestion> => apiFetch<LoanPaymentSuggestion>(`/loans/${id}/payments/suggest`, json("POST", body))
export const createLoanPayment = (id: number, body: LoanPaymentBody): Promise<LoanPayment> =>
  apiFetch<LoanPayment>(`/loans/${id}/payments`, json("POST", body))
export const updateLoanPayment = (id: number, body: LoanPaymentUpdateBody): Promise<LoanPayment> =>
  apiFetch<LoanPayment>(`/loan-payments/${id}`, json("PATCH", body))
export const deleteLoanPayment = (id: number): Promise<void> => apiFetch<void>(`/loan-payments/${id}`, { method: "DELETE" })

export type ProfitToComeShares = Schemas["ProfitToComeSharesOut"]

/** Each partner's share of the profit still to come under today's shares (information only, accounting-rules §11). */
export function getProfitToComeShares(): Promise<ProfitToComeShares> {
  return apiFetch<ProfitToComeShares>("/partners/profit-to-come")
}

export type CategoryReport = Schemas["CategoryReportOut"]
export type CategoryNode = Schemas["CategoryNodeOut"]
export type CategoryProduct = Schemas["CategoryProductOut"]

/** Products sold, grouped by today's category tree; the totals equal the P&L's items_revenue and cogs. */
export function getCategoryReport(r: DateRangeParams): Promise<CategoryReport> {
  return apiFetch<CategoryReport>(reportUrl("/reports/categories", r))
}

export function getShippingSummary(r: DateRangeParams): Promise<ShippingSummary> {
  return apiFetch<ShippingSummary>(reportUrl("/reports/shipping", r))
}

export type ShippingByChannel = Schemas["ShippingByChannelOut"]

/** Shipped orders (channels that apply postage) per channel; channels with none are omitted. */
export function getShippingByChannel(r: DateRangeParams): Promise<ShippingByChannel[]> {
  return apiFetch<ShippingByChannel[]>(reportUrl("/reports/shipping-by-channel", r))
}

export type WasteReportRow = Schemas["WasteReportOut"]

/** WASTE movements per item; cost null = every movement's cost unknown. Their known costs sum to the P&L waste_cost. */
export function getWasteReport(r: DateRangeParams): Promise<WasteReportRow[]> {
  return apiFetch<WasteReportRow[]>(reportUrl("/reports/waste", r))
}

export type PaymentMethodReportRow = Schemas["PaymentMethodReportRowOut"]

/** One row per payment method (sorted by name), then the "no method" row (payment_method_id null). */
export function getPaymentMethodReport(r: DateRangeParams): Promise<PaymentMethodReportRow[]> {
  return apiFetch<PaymentMethodReportRow[]>(reportUrl("/reports/payment-methods", r))
}

export type PurchasesSummary = Schemas["PurchasesSummaryOut"]

/** Σ line totals and counts of STOCK material / service / product purchase lines and the invoices in range; not P&L. */
export function getPurchasesSummary(r: DateRangeParams): Promise<PurchasesSummary> {
  return apiFetch<PurchasesSummary>(reportUrl("/reports/purchases", r))
}

// ------------------------------------------------------------ payment methods

export type PaymentMethod = Schemas["PaymentMethodOut"]
export type PaymentMethodCreate = Schemas["PaymentMethodCreate"]
export type PaymentMethodUpdate = Schemas["PaymentMethodUpdate"]
export type FeePreview = Schemas["FeePreviewOut"]

/** Sorted by name; inactive methods only when asked. Each carries pending_order_count. */
export function listPaymentMethods(includeInactive = false): Promise<PaymentMethod[]> {
  return apiFetch<PaymentMethod[]>(`/payment-methods?include_inactive=${includeInactive}`)
}

export function createPaymentMethod(body: PaymentMethodCreate): Promise<PaymentMethod> {
  return apiFetch<PaymentMethod>("/payment-methods", { method: "POST", body: JSON.stringify(body) })
}

/** Only the fields present change. A rule or days change while orders are pending is a 409. */
export function updatePaymentMethod(id: number, patch: PaymentMethodUpdate): Promise<PaymentMethod> {
  return apiFetch<PaymentMethod>(`/payment-methods/${id}`, { method: "PATCH", body: JSON.stringify(patch) })
}

export function deactivatePaymentMethod(id: number): Promise<PaymentMethod> {
  return apiFetch<PaymentMethod>(`/payment-methods/${id}/deactivate`, { method: "POST" })
}

export function reactivatePaymentMethod(id: number): Promise<PaymentMethod> {
  return apiFetch<PaymentMethod>(`/payment-methods/${id}/reactivate`, { method: "POST" })
}

/** The fee the method charges on a customer_total of `amount` (integer Rial), computed by the backend. */
export function getFeePreview(id: number, amount: number, signal?: AbortSignal): Promise<FeePreview> {
  return apiFetch<FeePreview>(`/payment-methods/${id}/fee-preview?amount=${amount}`, { signal })
}

// ------------------------------------------------------------ discount reasons

export type DiscountReason = Schemas["DiscountReasonOut"]

/** The preset reasons for line and order discounts, in the order they were made. */
export function listDiscountReasons(includeInactive = false): Promise<DiscountReason[]> {
  return apiFetch<DiscountReason[]>(`/discount-reasons?include_inactive=${includeInactive}`)
}

export function createDiscountReason(body: Schemas["DiscountReasonCreate"]): Promise<DiscountReason> {
  return apiFetch<DiscountReason>("/discount-reasons", { method: "POST", body: JSON.stringify(body) })
}

export function updateDiscountReason(id: number, patch: Schemas["DiscountReasonUpdate"]): Promise<DiscountReason> {
  return apiFetch<DiscountReason>(`/discount-reasons/${id}`, { method: "PATCH", body: JSON.stringify(patch) })
}

// ------------------------------------------------------------ settlements

export type PendingMethod = Schemas["PendingMethodOut"]
export type PendingDateGroup = Schemas["PendingDateGroupOut"]
export type PendingMonthGroup = Schemas["PendingMonthGroupOut"]
export type PendingGroup = PendingDateGroup | PendingMonthGroup
export type PendingOrder = Schemas["PendingOrderOut"]
export type Settlement = Schemas["SettlementOut"]
export type SettlementListItem = Schemas["SettlementListItemOut"]
export type SettlementOrder = Schemas["SettlementOrderOut"]
export type SettlementCreate = Schemas["SettlementCreate"]
export type SettlementUpdate = Schemas["SettlementUpdate"]

/**
 * Paid orders with a payment method not yet in a settlement, one entry per
 * method (inactive ones included), ordered by name. Date groups for
 * IMMEDIATE / DAYS_AFTER, Jalali-month groups (with can_settle) for
 * DAY_OF_NEXT_MONTH. Orders carry no payment_reference (join listOrders).
 */
export function getPendingSettlements(paymentMethodId?: number | null): Promise<PendingMethod[]> {
  return apiFetch<PendingMethod[]>(
    paymentMethodId == null ? "/settlements/pending" : `/settlements/pending?payment_method_id=${paymentMethodId}`
  )
}

/** Newest first (settled_date DESC, id DESC); no orders (getSettlement has them). */
export function listSettlements(f: { paymentMethodId?: number | null; from?: string | null; to?: string | null } = {}): Promise<SettlementListItem[]> {
  const qs = new URLSearchParams()
  if (f.paymentMethodId != null) qs.set("payment_method_id", String(f.paymentMethodId))
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  const s = qs.toString()
  return apiFetch<SettlementListItem[]>(`/settlements${s ? `?${s}` : ""}`)
}

export function getSettlement(settlementId: number): Promise<Settlement> {
  return apiFetch<Settlement>(`/settlements/${settlementId}`)
}

/**
 * IMMEDIATE / DAYS_AFTER: order_ids; DAY_OF_NEXT_MONTH: jalali_year +
 * jalali_month of an ended month. difference (received − expected) comes back
 * computed. 409 / 422 messages: lib/settlements.ts classifySettlementError.
 */
export function createSettlement(body: SettlementCreate): Promise<Settlement> {
  return apiFetch<Settlement>("/settlements", { method: "POST", body: JSON.stringify(body) })
}

/** Only amount_received, settled_date and note; only the fields present change, note null clears it. */
export function updateSettlement(settlementId: number, patch: SettlementUpdate): Promise<Settlement> {
  return apiFetch<Settlement>(`/settlements/${settlementId}`, { method: "PATCH", body: JSON.stringify(patch) })
}

// ------------------------------------------------------------ partners (accounting-rules section 11)

export type Partner = Schemas["PartnerOut"]
export type PartnerUpdate = Schemas["PartnerUpdate"]
export type PartnerBalances = Schemas["PartnerBalancesOut"]
export type PartnerBalance = Schemas["PartnerBalanceOut"]
export type PartnerDetail = Schemas["PartnerDetailOut"]
export type PartnerMovement = Schemas["PartnerMovementOut"]
export type PartnerMovementCreate = Schemas["PartnerMovementCreate"]
export type PartnerMovementUpdate = Schemas["PartnerMovementUpdate"]
export type PartnerMovementPreviewIn = Schemas["PartnerMovementPreviewIn"]
export type PartnerMovementPreview = Schemas["PartnerMovementPreviewOut"]
export type ShareSets = Schemas["ShareSetsOut"]
export type ShareSet = Schemas["ShareSetOut"]
export type ShareSetCreate = Schemas["ShareSetCreate"]
export type Closing = Schemas["ClosingOut"]
export type ClosingPreview = Schemas["ClosingPreviewOut"]

/** Every partner, active or not, with the totals; db/ computes every figure. */
export function getPartnerBalances(): Promise<PartnerBalances> {
  return apiFetch<PartnerBalances>("/partners/balances")
}

export function getPartnerLedger(partnerId: number): Promise<PartnerDetail> {
  return apiFetch<PartnerDetail>(`/partners/${partnerId}/ledger`)
}

/** 409 PARTNER_HAS_SHARE while the partner is in the current or a later share set. */
/** Inactive partners included: the only answer that carries phone and notes. */
export function listPartners(): Promise<Partner[]> {
  return apiFetch<Partner[]>("/partners?active_only=false")
}

export function updatePartner(partnerId: number, body: PartnerUpdate): Promise<Partner> {
  return apiFetch<Partner>(`/partners/${partnerId}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** Active again, with no share: a new share set gives one. */
export function reactivatePartner(partnerId: number): Promise<Partner> {
  return apiFetch<Partner>(`/partners/${partnerId}/reactivate`, { method: "POST" })
}

export function deactivatePartner(partnerId: number): Promise<Partner> {
  return apiFetch<Partner>(`/partners/${partnerId}/deactivate`, { method: "POST" })
}

export function listShareSets(): Promise<ShareSets> {
  return apiFetch<ShareSets>("/partner-shares")
}

/** Sets (or replaces) the shares from a Jalali month on; new_partners are created in the same write. */
export function saveShareSet(body: ShareSetCreate): Promise<ShareSets> {
  return apiFetch<ShareSets>("/partner-shares", { method: "POST", body: JSON.stringify(body) })
}

export function deleteShareSet(setId: number): Promise<ShareSets> {
  return apiFetch<ShareSets>(`/partner-shares/${setId}`, { method: "DELETE" })
}

export function listPartnerMovements(): Promise<PartnerMovement[]> {
  return apiFetch<PartnerMovement[]>("/partner-movements")
}

/** Writes nothing: the balance before and after, and whether it makes or deepens an advance. */
export function previewPartnerMovement(body: PartnerMovementPreviewIn): Promise<PartnerMovementPreview> {
  return apiFetch<PartnerMovementPreview>("/partner-movements/preview", { method: "POST", body: JSON.stringify(body) })
}

export function createPartnerMovement(body: PartnerMovementCreate): Promise<PartnerMovement> {
  return apiFetch<PartnerMovement>("/partner-movements", { method: "POST", body: JSON.stringify(body) })
}

/** Only the fields present change; note null clears it. */
export function updatePartnerMovement(movementId: number, patch: PartnerMovementUpdate): Promise<PartnerMovement> {
  return apiFetch<PartnerMovement>(`/partner-movements/${movementId}`, { method: "PATCH", body: JSON.stringify(patch) })
}

export function deletePartnerMovement(movementId: number): Promise<void> {
  return apiFetch<void>(`/partner-movements/${movementId}`, { method: "DELETE" })
}

/** Newest first, each with the profit of its period now and the change since closing. */
export type ClosingSpan = Schemas["ClosingSpanOut"]

/** The closing whose period contains the local day, or null: for the closed-day warning. */
export function getClosingForDay(day: string): Promise<Schemas["ClosingForDayOut"]> {
  return apiFetch<Schemas["ClosingForDayOut"]>(`/closings/for-day?date=${day}`)
}

export function listClosings(): Promise<Closing[]> {
  return apiFetch<Closing[]>("/closings")
}

export function previewClosing(periodEnd: string): Promise<ClosingPreview> {
  return apiFetch<ClosingPreview>("/closings/preview", { method: "POST", body: JSON.stringify({ period_end: periodEnd }) })
}

export function closePeriod(periodEnd: string, note: string | null): Promise<Closing> {
  return apiFetch<Closing>("/closings", { method: "POST", body: JSON.stringify({ period_end: periodEnd, note }) })
}

/** Only the latest active closing can be reopened. */
export function reopenClosing(closingId: number, note: string | null): Promise<Closing> {
  return apiFetch<Closing>(`/closings/${closingId}/reopen`, { method: "POST", body: JSON.stringify({ note }) })
}

// ------------------------------------------------------------ consignment («امانی», accounting-rules section 24)

export type Consignee = Schemas["ConsigneeOut"]
export type ConsigneeDetail = Schemas["ConsigneeDetailOut"]
export type ConsigneeCreate = Schemas["ConsigneeCreate"]
export type ConsigneeUpdate = Schemas["ConsigneeUpdate"]
export type Handover = Schemas["HandoverOut"]
export type HandoverSummary = Schemas["HandoverSummaryOut"]
export type HandoverLine = Schemas["HandoverLineOut"]
export type HandoverCreate = Schemas["HandoverCreate"]
export type HandoverUpdate = Schemas["HandoverUpdate"]
export type HandoverPreview = Schemas["HandoverPreviewOut"]
export type HandoverCancelPreview = Schemas["HandoverCancelPreviewOut"]
export type OpenLine = Schemas["OpenLineOut"]
export type ConsigneeSale = Schemas["SaleOut"]
export type ConsigneeSaleCreate = Schemas["ConsigneeSaleCreate"]
export type SalePreview = Schemas["SalePreviewOut"]
export type ConsigneeReturnCreate = Schemas["ConsigneeReturnCreate"]
export type ConsigneeReturnPreview = Schemas["ConsigneeReturnPreviewOut"]
export type ConsigneePayment = Schemas["ConsigneePaymentOut"]
export type ConsigneePaymentCreate = Schemas["ConsigneePaymentCreate"]
export type ConsigneePaymentUpdate = Schemas["ConsigneePaymentUpdate"]
export type ConsigneeAllocation = Schemas["AllocationPreviewOut"]
export type ConsignmentSummary = Schemas["ConsignmentSummaryOut"]
export type ConsignmentPayment = Schemas["ConsignmentPaymentOut"]

/** Consignees by name with the goods they hold (units, value at cost and at price) and what they owe now. */
export function listConsignees(includeInactive = false): Promise<Consignee[]> {
  return apiFetch<Consignee[]>(`/consignees${includeInactive ? "?include_inactive=true" : ""}`)
}

/** One consignee: figures, goods still out per line, hand-overs, returns, sales (with paid status) and payments. */
export function getConsignee(consigneeId: number): Promise<ConsigneeDetail> {
  return apiFetch<ConsigneeDetail>(`/consignees/${consigneeId}`)
}

/** 409 NAME_DUPLICATE (entity consignee) for a taken name. */
export function createConsignee(body: ConsigneeCreate): Promise<ConsigneeDetail> {
  return apiFetch<ConsigneeDetail>("/consignees", { method: "POST", body: JSON.stringify(body) })
}

/** Only the fields present change; phone and notes can be cleared with null. */
export function updateConsignee(consigneeId: number, body: ConsigneeUpdate): Promise<ConsigneeDetail> {
  return apiFetch<ConsigneeDetail>(`/consignees/${consigneeId}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** Read-only: prices, frozen costs, units from stock / to make, and every refusal as `blockers`. Writes nothing. */
export function previewHandover(body: HandoverCreate): Promise<HandoverPreview> {
  return apiFetch<HandoverPreview>("/consignments/preview", { method: "POST", body: JSON.stringify(body) })
}

/** Goods leave the shelf; nothing reaches the P&L until they are reported sold. */
export function createHandover(body: HandoverCreate): Promise<Handover> {
  return apiFetch<Handover>("/consignments", { method: "POST", body: JSON.stringify(body) })
}

export function getHandover(consignmentId: number): Promise<Handover> {
  return apiFetch<Handover>(`/consignments/${consignmentId}`)
}

/** Only the fields present change: the day, the note (null clears it) and line prices. */
export function updateHandover(consignmentId: number, body: HandoverUpdate): Promise<Handover> {
  return apiFetch<Handover>(`/consignments/${consignmentId}`, { method: "PATCH", body: JSON.stringify(body) })
}

/** What cancelling puts back, and every refusal as `blockers`. */
export function getHandoverCancelPreview(consignmentId: number): Promise<HandoverCancelPreview> {
  return apiFetch<HandoverCancelPreview>(`/consignments/${consignmentId}/cancel-preview`)
}

export function cancelHandover(consignmentId: number, reason: string): Promise<Handover> {
  return apiFetch<Handover>(`/consignments/${consignmentId}/cancel`, { method: "POST", body: JSON.stringify({ reason }) })
}

/** What the sale would book (revenue, COGS, profit) and every refusal as `blockers`. */
export function previewConsigneeSale(consigneeId: number, body: ConsigneeSaleCreate): Promise<SalePreview> {
  return apiFetch<SalePreview>(`/consignees/${consigneeId}/sales/preview`, { method: "POST", body: JSON.stringify(body) })
}

/** One CONSIGNMENT order (PENDING): revenue and COGS at the frozen price and cost. Undo = voidOrder. */
export function createConsigneeSale(consigneeId: number, body: ConsigneeSaleCreate): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/consignees/${consigneeId}/sales`, { method: "POST", body: JSON.stringify(body) })
}

export function previewConsigneeReturn(consigneeId: number, body: ConsigneeReturnCreate): Promise<ConsigneeReturnPreview> {
  return apiFetch<ConsigneeReturnPreview>(`/consignees/${consigneeId}/returns/preview`, { method: "POST", body: JSON.stringify(body) })
}

/** Unsold units back into stock at the frozen cost; no P&L effect. Returns the consignee as it is now. */
export function createConsigneeReturn(consigneeId: number, body: ConsigneeReturnCreate): Promise<ConsigneeDetail> {
  return apiFetch<ConsigneeDetail>(`/consignees/${consigneeId}/returns`, { method: "POST", body: JSON.stringify(body) })
}

/** Money received: allocations omitted = oldest open sale first; never more than is owed (409). */
export function createConsigneePayment(body: ConsigneePaymentCreate): Promise<ConsigneePayment> {
  return apiFetch<ConsigneePayment>("/consignee-payments", { method: "POST", body: JSON.stringify(body) })
}

/** Only the day, method, reference and note change. */
export function updateConsigneePayment(paymentId: number, patch: ConsigneePaymentUpdate): Promise<ConsigneePayment> {
  return apiFetch<ConsigneePayment>(`/consignee-payments/${paymentId}`, { method: "PATCH", body: JSON.stringify(patch) })
}

/** Hard delete with its allocations (the audit log keeps them); the consignee owes it again. */
export function deleteConsigneePayment(paymentId: number): Promise<void> {
  return apiFetch<void>(`/consignee-payments/${paymentId}`, { method: "DELETE" })
}

/** How `amount` (integer Rial) would be split over the open sales, oldest first; 409 above the balance. */
export function getConsigneeAllocationPreview(consigneeId: number, amount: number): Promise<ConsigneeAllocation[]> {
  const qs = new URLSearchParams({ consignee_id: String(consigneeId), amount: String(amount) })
  return apiFetch<ConsigneeAllocation[]>(`/consignee-payments/allocation-preview?${qs}`)
}

/** Goods out and owed per consignee and in total; sales and payments for the range (local days, either end optional). */
export function getConsignmentSummary(f: { from?: string | null; to?: string | null } = {}): Promise<ConsignmentSummary> {
  const qs = new URLSearchParams()
  if (f.from) qs.set("start_date", f.from)
  if (f.to) qs.set("end_date", f.to)
  return apiFetch<ConsignmentSummary>(`/consignment/summary${qs.size ? `?${qs}` : ""}`)
}
