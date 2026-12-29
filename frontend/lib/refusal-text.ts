/**
 * The Persian text of a refusal from the backend, by its `code`. lib/api.ts puts it on the ApiError in place of the
 * backend's English message, so a screen with no wording of its own for a code never shows English. A screen that
 * classifies the code itself (lib/*.ts, its copy.ts) still shows its own, more specific text: these are the fallback.
 * No React and no money (an amount would need the display currency), so `npm test` can run it.
 */

import type { ErrorCode } from "./error-codes.ts"
import { toPersianDigits } from "./persian-numbers.ts"

type Details = Record<string, unknown>
type Text = string | ((d: Details) => string)

/** A name from `details`, as « «…»», or nothing when the refusal did not carry it. */
const named = (d: Details, key: string): string => {
  const v = d[key]
  return typeof v === "string" && v !== "" ? ` «${v}»` : ""
}

const STOCKTAKE_AFTER = (d: Details, what: string) =>
  `موجودیِ${named(d, "item_name") || " این قلم"} بعد از ${what} شمارش شده است؛ این کار آن شمارش را به هم می‌زند.`

/** Every code but APP_ERROR (the 500 catch-all: nobody expected it, so its own message and code are shown). */
export const REFUSAL_TEXTS: Record<Exclude<ErrorCode, "APP_ERROR">, Text> = {
  NOT_FOUND: "این مورد پیدا نشد؛ شاید حذف شده باشد. صفحه را تازه کنید.", // NEW
  VALIDATION_FAILED: "اطلاعات واردشده پذیرفته نشد. مقدارها را بررسی کنید و دوباره امتحان کنید.", // NEW
  CONFLICT: "این کار با وضعیت فعلی ممکن نیست. صفحه را تازه کنید و دوباره امتحان کنید.", // NEW
  INSUFFICIENT_STOCK: (d) => `موجودیِ${named(d, "item_name") || " این قلم"} کافی نیست.`, // NEW

  MONTH_ALREADY_SETTLED: "این ماه قبلاً تسویه شده است.", // NEW
  ORDER_NOT_PAID: "این سفارش پرداخت نشده است.", // NEW
  ORDER_ALREADY_SETTLED: "این سفارش در یک تسویه آمده است؛ اول آن تسویه را برگردانید.", // NEW
  DATE_IN_FUTURE: "تاریخ نمی‌تواند در آینده باشد.", // NEW

  PAYMENT_METHOD_INACTIVE: "این روش پرداخت غیرفعال است. روش دیگری انتخاب کنید.", // NEW
  PAYMENT_METHOD_REQUIRED: "روش پرداخت را انتخاب کنید.", // NEW
  PAYMENT_METHOD_NOT_FOUND: "این روش پرداخت پیدا نشد. صفحه را تازه کنید.", // NEW
  PAYMENT_METHOD_RULE_PENDING: "این روش پرداخت سفارش‌های تسویه‌نشده دارد؛ قاعدهٔ تسویهٔ آن تا تسویهٔ آن‌ها تغییر نمی‌کند.", // NEW
  PAYMENT_METHOD_DUPLICATE_NAME: "روش پرداختی با این نام هست. نام دیگری بنویسید.", // NEW

  SETTLEMENT_MONTH_NOT_ENDED: "این ماه هنوز تمام نشده است؛ تسویهٔ آن بعد از پایان ماه ثبت می‌شود.", // NEW
  SETTLEMENT_NOTHING_PENDING: "در این ماه سفارشی منتظر تسویه نیست.", // NEW
  SETTLEMENT_RACED: "سفارش‌های این تسویه همین حالا تغییر کردند. صفحه را تازه کنید و دوباره امتحان کنید.", // NEW
  SETTLEMENT_CONFLICT: "این تسویه با یک تسویهٔ دیگر تداخل دارد. صفحه را تازه کنید.", // NEW
  SETTLEMENT_DATE_BEFORE_MONTH_END: "تاریخ تسویه نمی‌تواند پیش از پایان آن ماه باشد.", // NEW
  SETTLEMENT_DATE_BEFORE_PAID: "تاریخ تسویه نمی‌تواند پیش از روز پرداختِ سفارش‌های آن باشد.", // NEW
  SETTLEMENT_WHOLE_MONTHS_ONLY: "این روش پرداخت فقط ماهِ کامل را تسویه می‌کند.", // NEW
  SETTLEMENT_ORDER_WRONG_METHOD: "یکی از سفارش‌ها با روش پرداخت دیگری ثبت شده است.", // NEW
  SETTLEMENT_NOT_MONTHLY: "این روش پرداخت تسویهٔ ماهانه ندارد.", // NEW

  PERIOD_CLOSED: "این روز در دورهٔ بسته‌شده است؛ این تغییر در آن ممکن نیست.", // NEW
  SHARE_SUM: "جمع سهم‌ها باید دقیقاً ۱۰۰٪ باشد.", // NEW
  SHARE_MONTH_PAST: "سهمِ ماهی که تمام شده تغییر نمی‌کند.", // NEW
  SHARE_SET_NOT_DELETABLE: "این تغییر سهم را نمی‌شود حذف کرد.", // NEW
  PARTNER_HAS_SHARE: "این شریک هنوز در این ماه یا ماه‌های بعد سهم دارد؛ اول سهم‌ها را تغییر دهید.", // NEW
  PARTNER_MOVEMENT_FROM_PAYOUT: "این برداشت از پرداخت سودِ قدیمی آمده است و تغییر نمی‌کند.", // NEW
  CLOSING_NOT_AFTER_LAST: "پایان دوره باید بعد از پایان آخرین دورهٔ بسته‌شده باشد.", // NEW
  CLOSING_NOT_LATEST: "فقط آخرین دورهٔ بسته‌شده را می‌شود بازگشایی کرد.", // NEW
  CLOSING_ALREADY_REOPENED: "این دوره قبلاً بازگشایی شده است.", // NEW
  BANK_MONTH_NOT_ENDED: "ماندهٔ بانک فقط برای ماهی ثبت می‌شود که تمام شده است.", // NEW

  EXPENSE_FROM_LOAN: "این هزینه از یک وام آمده است؛ از صفحهٔ همان وام تغییر می‌کند.", // NEW
  LOAN_HAS_PAYMENTS: "این وام پرداخت دارد؛ اول پرداخت‌هایش را حذف کنید.", // NEW
  LOAN_PRINCIPAL_EXCEEDED: "بخش اصل از بدهی باقی‌ماندهٔ وام بیشتر است.", // NEW
  LOAN_PAYMENT_BEFORE_RECEIVED: "تاریخ نمی‌تواند پیش از روز دریافت وام باشد.", // NEW

  CATEGORY_IN_USE: "این دسته هنوز محصول یا متریال دارد؛ اول آن‌ها را جابه‌جا کنید.", // NEW
  CATEGORY_HAS_SUBCATEGORIES: "این دسته زیردسته دارد.", // NEW
  CATEGORY_PARENT_INACTIVE: "دستهٔ بالاترِ این دسته بایگانی شده است؛ اول آن را فعال کنید.", // NEW
  CATEGORY_DUPLICATE_NAME: "دسته‌ای با این نام هست. نام دیگری بنویسید.", // NEW

  PRODUCT_NO_RECIPE: (d) => `محصول${named(d, "product_name")} دستور ساخت ندارد.`, // NEW
  PRODUCT_NO_UNIT_COST: (d) => `بهای محصول${named(d, "product_name")} هنوز ثبت نشده است.`, // NEW
  COST_ALREADY_SET: (d) => `بهای${named(d, "item_name") || " این قلم"} قبلاً ثبت شده است. صفحه را تازه کنید.`, // NEW
  STOCKTAKE_AFTER_WASTE: (d) =>
    `پس از این ضایعات${named(d, "item_name") || " این قلم"} در شمارش موجودی شمرده شده است؛ تغییر یا برگرداندن آن ممکن نیست. فقط توضیح قابل ویرایش است.`, // NEW
  COST_CHANGED: (d) => `بهای${named(d, "item_name") || " این قلم"} در این فاصله تغییر کرده است. بهای تازه را ببینید و دوباره امتحان کنید.`, // NEW
  MATERIAL_NO_UNIT_COST: (d) => `بهای${named(d, "material_name") || " این متریال"} هنوز ثبت نشده است؛ اول «ثبت بها» را بزنید.`, // NEW
  SUPPLIER_NOT_FOUND: "این تأمین‌کننده پیدا نشد. صفحه را تازه کنید.", // NEW

  NAME_DUPLICATE: "این نام قبلاً ثبت شده است. نام دیگری بنویسید.", // NEW

  AMOUNT_TOO_LARGE: "این مبلغ از سقف مجاز بزرگ‌تر است.", // NEW
  QUANTITY_NOT_WHOLE: "تعداد باید عدد صحیح باشد.", // NEW
  QUANTITY_OUT_OF_RANGE: "این مقدار بیرون از محدودهٔ مجاز است.", // NEW
  PAID_DATE_NOT_ALLOWED: "تاریخ پرداخت فقط هنگام پرداخت‌شدنِ سفارش داده می‌شود.", // NEW

  PACKAGING_KIT_NOT_FOUND: "این بسته‌بندی پیدا نشد. صفحه را تازه کنید.", // NEW
  PACKAGING_KIT_INACTIVE: "این بسته‌بندی غیرفعال است. بسته‌بندی دیگری انتخاب کنید.", // NEW

  STOCKTAKE_STALE: "موجودیِ بعضی قلم‌ها از وقتی شمارش را شروع کردید تغییر کرده است. صفحه را تازه کنید و دوباره بشمارید.", // NEW

  ORDER_ALREADY_VOIDED: "این سفارش باطل شده است.", // NEW
  ORDER_HAS_RETURN: "این سفارش لغو یا مرجوع شده است و باطل نمی‌شود.", // NEW
  ORDER_NOT_COMMITTED: "این سفارش پیش‌نویس است و چیزی برای باطل‌کردن ندارد.", // NEW
  STOCKTAKE_AFTER_SALE: (d) => STOCKTAKE_AFTER(d, "این فروش"), // NEW
  VOID_REASON_REQUIRED: "دلیل را بنویسید.", // NEW
  ORDER_BULK_NOT_ELIGIBLE: "وضعیت بعضی از سفارش‌های انتخاب‌شده تغییر کرده است؛ هیچ‌کدام تغییر نکرد. فهرست را تازه کنید.", // NEW
  ORDER_EDIT_NOT_ALLOWED: "مبلغ‌ها و تاریخ‌های این سفارش در وضعیت فعلی‌اش تغییر نمی‌کند.", // NEW
  ORDER_DUPLICATE_ITEM: "یک محصول دو بار در سفارش آمده است؛ آن را در یک ردیف بنویسید.", // NEW
  RECIPE_CHANGED_SINCE_SALE: (d) => `دستور ساختِ${named(d, "product_name") || " این محصول"} بعد از این فروش تغییر کرده است؛ تعداد ساخته‌شده را نمی‌شود کم کرد.`, // NEW
  PRODUCT_INACTIVE: (d) => `محصول${named(d, "product_name")} بایگانی شده است.`, // NEW
  ORDER_RETURN_NOT_ALLOWED: "این سفارش در وضعیت فعلی‌اش لغو یا مرجوع نمی‌شود.", // NEW

  SUPPLIER_REQUIRED_FOR_CREDIT: "برای خریدی که کامل پرداخت نشده، تأمین‌کننده را انتخاب کنید.", // NEW
  SUPPLIER_PAYMENT_EXCEEDS_DUE: "مبلغِ پرداخت برای این خرید از ماندهٔ بدهیِ آن بیشتر است.", // NEW
  SUPPLIER_PAYMENT_EXCEEDS_BALANCE: "این پرداخت از کل بدهی به این تأمین‌کننده بیشتر است.", // NEW
  SUPPLIER_PAYMENT_SUPPLIER_MISMATCH: "یکی از خریدها مال این تأمین‌کننده نیست.", // NEW
  SUPPLIER_PAYMENT_ALLOCATION_MISMATCH: "جمع مبلغِ خریدها با مبلغ پرداخت برابر نیست.", // NEW
  SUPPLIER_PAYMENT_BEFORE_PURCHASE: "روز پرداخت نمی‌تواند پیش از روز خرید باشد.", // NEW
  SUPPLIER_PAYMENT_NOT_FOUND: "این پرداخت پیدا نشد؛ شاید حذف شده باشد. صفحه را تازه کنید.", // NEW
  PURCHASE_NOT_FOUND: "این خرید پیدا نشد؛ شاید حذف شده باشد. صفحه را تازه کنید.", // NEW

  PURCHASE_DUPLICATE_ITEM: "این قلم دو بار در فاکتور خرید آمده است؛ آن را در یک ردیف بنویسید.", // NEW
  SERVICE_PURCHASE_NEEDS_TOTAL: (d) => `مبلغ خدمتِ${named(d, "material_name") || " این ردیف"} را بنویسید؛ با مبلغ صفر، قیمت آن پاک می‌شود.`, // NEW

  PURCHASE_ALREADY_CANCELLED: "این خرید قبلاً لغو شده است.", // NEW
  PURCHASE_HAS_PAYMENTS: "برای این خرید پرداخت ثبت شده است؛ اول تکلیف پرداخت‌ها را روشن کنید.", // NEW
  PURCHASE_STOCK_USED: (d) => `از موجودیِ${named(d, "item_name") || " این قلم"} کمتر از مقدار این خرید مانده است.`, // NEW
  STOCKTAKE_AFTER_PURCHASE: (d) => STOCKTAKE_AFTER(d, "این خرید"), // NEW
  PURCHASE_COST_CHANGED_SINCE: (d) => `بهای${named(d, "item_name") || " این قلم"} بعد از این خرید تغییر کرده است.`, // NEW
  PURCHASE_COST_HISTORY_UNKNOWN: (d) => `سابقهٔ بهای${named(d, "item_name") || " این قلم"} در زمان این خرید نگه داشته نشده است.`, // NEW
  PURCHASE_CORRECTION_BELOW_PAID: "جمعِ اصلاح‌شده از مبلغی که برای این خرید پرداخت شده کمتر است.", // NEW

  CONSIGNEE_INACTIVE: (d) => `امانت‌دار${named(d, "consignee_name")} غیرفعال است.`, // NEW
  CONSIGNMENT_DUPLICATE_ITEM: "یک قلم دو بار آمده است؛ آن را در یک ردیف بنویسید.", // NEW
  CONSIGNMENT_ALREADY_CANCELLED: "این تحویل امانی قبلاً لغو شده است.", // NEW
  CONSIGNMENT_HAS_ACTIVITY: "برای این تحویل امانی فروش یا برگشت ثبت شده است؛ این تغییر ممکن نیست.", // NEW
  STOCKTAKE_AFTER_HANDOVER: (d) => STOCKTAKE_AFTER(d, "این تحویل"), // NEW
  CONSIGNMENT_LINE_MISMATCH: "این ردیف جزو تحویل‌های فعالِ این امانت‌دار نیست. صفحه را تازه کنید.", // NEW
  CONSIGNMENT_QUANTITY_EXCEEDS_OUT: (d) => `از${named(d, "product_name") || " این محصول"} این تعداد نزد امانت‌دار نمانده است.`, // NEW
  CONSIGNMENT_DATE_BEFORE_HANDOVER: "روز فروش یا برگشت نمی‌تواند پیش از روز تحویل باشد.", // NEW
  CONSIGNMENT_ORDER_LOCKED: "این فروش امانی است؛ فقط متن آن تغییر می‌کند و برای برگرداندنش باید باطل شود.", // NEW
  CONSIGNMENT_SALE_HAS_PAYMENTS: "برای این فروش امانی پرداخت ثبت شده است؛ اول آن پرداخت‌ها را حذف کنید.", // NEW
  CONSIGNEE_PAYMENT_EXCEEDS_BALANCE: "این دریافت از کل بدهی امانت‌دار بیشتر است.", // NEW
  CONSIGNEE_PAYMENT_EXCEEDS_DUE: "مبلغِ دریافت برای این فروش از ماندهٔ آن بیشتر است.", // NEW
  CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH: "جمع مبلغِ فروش‌ها با مبلغ دریافت برابر نیست.", // NEW
  CONSIGNEE_PAYMENT_ORDER_MISMATCH: "این سفارش، فروش بازِ همین امانت‌دار نیست.", // NEW
  CONSIGNEE_PAYMENT_BEFORE_SALE: "روز دریافت نمی‌تواند پیش از روز فروش باشد.", // NEW

  ORDER_NOT_SHORT: "همهٔ محصولات و متریال این سفارش موجود است؛ آن را عادی ثبت کنید.", // NEW
  ORDER_AWAITING_MATERIALS: "این سفارش در انتظار متریال است؛ این کار بعد از «ساخت و ارسال» ممکن است.", // NEW
  ORDER_NOT_AWAITING: "این سفارش در انتظار متریال نیست. صفحه را تازه کنید.", // NEW
  FULFIL_STOCK_SHORT: "موجودی هنوز برای ساخت و ارسال کافی نیست.", // NEW
  STOCK_WANTED_BY_WAITING: "سفارش‌های در انتظار متریال به این موجودی نیاز دارند؛ چیزی ذخیره نشد.", // NEW
  FULFIL_DATE_BEFORE_ORDER: "روز ساخت و ارسال نمی‌تواند پیش از روز ثبت سفارش باشد.", // NEW

  ORDER_DISCOUNT_TOO_LARGE: "تخفیف کل فاکتور از جمع اقلام بیشتر است.", // NEW
  DISCOUNT_REASON_NOT_FOUND: "این دلیل تخفیف پیدا نشد؛ دلیل دیگری انتخاب کنید.", // NEW
  DISCOUNT_REASON_INACTIVE: (d) => `دلیل تخفیف${named(d, "discount_reason_name")} غیرفعال است؛ دلیل دیگری انتخاب کنید.`, // NEW

  SAZITO_ORDER_CHANGED: "این سفارش در سازیتو تغییر کرده است؛ صفحه را تازه کنید و دوباره بررسی کنید.", // NEW
  SAZITO_ORDER_WRONG_STATE: "وضعیت این سفارش سازیتو تغییر کرده است؛ شاید قبلاً تأیید یا کنار گذاشته شده باشد. صفحه را تازه کنید.", // NEW
  SAZITO_ORDER_BLOCKED: "این سفارش سازیتو هنوز قابل تأیید نیست؛ موردهای مانده را روشن کنید.", // NEW
  SAZITO_LINK_REFUSED: "این سفارش را نمی‌شود به سفارش سازیتو وصل کرد.", // NEW

  SAZITO_NOT_CONNECTED: (d) =>
    d.reason === "no_start"
      ? "زمان شروع دریافت سفارش‌های سازیتو هنوز تعیین نشده یا نرسیده است." // NEW
      : "اتصال به سازیتو هنوز روی سرور راه‌اندازی نشده است.", // NEW
  SAZITO_PULL_TOO_SOON: (d) => {
    const seconds = typeof d.retry_after_seconds === "number" ? d.retry_after_seconds : 0
    const wait = seconds > 90 ? `${toPersianDigits(Math.ceil(seconds / 60))} دقیقهٔ دیگر` : "کمی بعد"
    return `سازیتو همین تازگی خوانده شده یا خواسته کمی صبر کنیم. ${wait} دوباره امتحان کنید.` // NEW
  },

  BACKUP_FAILED: "پشتیبان‌گیری انجام نشد.", // NEW

  AUTH_REQUIRED: "نشست شما تمام شده است؛ دوباره وارد شوید.", // NEW
  LOGIN_FAILED: "نام کاربری یا رمز اشتباه است.", // NEW
  LOGIN_LOCKED: (d) => {
    const seconds = typeof d.retry_after_seconds === "number" ? d.retry_after_seconds : 0
    const wait = seconds > 0 ? `${toPersianDigits(Math.ceil(seconds / 60))} دقیقهٔ دیگر` : "کمی بعد"
    return `چند بار رمز اشتباه وارد شد. ${wait} دوباره امتحان کنید.` // NEW
  },
  ONE_TIME_PASSWORD_EXPIRED: "مهلت این رمز یک‌بارمصرف تمام شده است؛ از مدیر رمز تازه بگیرید.", // NEW
  NO_USERS_YET: "هنوز کاربری ساخته نشده است.", // NEW
  PASSWORD_CHANGE_REQUIRED: "اول رمز تازه‌ای برای خودتان انتخاب کنید.", // NEW
  ROLE_NOT_ALLOWED: "دسترسی شما فقط برای دیدن است؛ این کار با مدیر است.", // NEW
  CSRF_FAILED: "این درخواست پذیرفته نشد. صفحه را تازه کنید و دوباره امتحان کنید.", // NEW
  SCREENS_OUTDATED: "برنامه به‌روز شده است و این صفحه هنوز نسخهٔ قبلی است. چیزی ثبت نشد؛ صفحه را تازه کنید و دوباره وارد کنید.", // NEW
  HOST_NOT_ALLOWED: "برنامه با این نشانی باز نمی‌شود.", // NEW
  USERNAME_TAKEN: "این نام کاربری قبلاً گرفته شده است. نام دیگری بنویسید.", // NEW
  USERNAME_INVALID: "نام کاربری ۳ تا ۳۲ حرف لاتین، رقم، نقطه یا خط تیره است و فاصله ندارد.", // NEW
  MOBILE_INVALID: "شمارهٔ موبایل درست نیست؛ مثلاً ۰۹۱۲۰۰۰۰۰۰۰.", // NEW
  PASSWORD_WEAK: (d) => {
    const least = toPersianDigits(typeof d.min_length === "number" ? d.min_length : 10)
    if (d.reason === "common") return "این رمز را راحت می‌شود حدس زد؛ رمز دیگری انتخاب کنید." // NEW
    if (d.reason === "long") return "این رمز بیش از حد بلند است." // NEW
    return `رمز باید دست‌کم ${least} نویسه باشد.` // NEW
  },
  PASSWORD_UNCHANGED: "رمز تازه همان رمز قبلی است؛ رمز دیگری انتخاب کنید.", // NEW
  CURRENT_PASSWORD_WRONG: "رمز فعلی اشتباه است.", // NEW
  LAST_MANAGER: "این تنها مدیر فعال است؛ اول مدیر دیگری بسازید.", // NEW
}

const PERSIAN_LETTER = /[؀-ۿ]/
const QUOTED_NAME = /«[^«»]*»/g
const LOWERCASE_LATIN = /[a-z]/

/**
 * A message written in Persian, not an English one that quotes a Persian name (`Material 'کاغذ' …`, or a payment
 * method's name at the start). Every English message has lowercase words of its own; a Persian one has Latin letters
 * only in a name in «…» or in a code such as INV-000012.
 */
const isPersianMessage = (message: string) =>
  PERSIAN_LETTER.test(message) && !LOWERCASE_LATIN.test(message.replace(QUOTED_NAME, ""))

/**
 * What an ApiError says: the Persian text of a known code, else the backend's own message (an unknown code, the
 * catch-all, or a message that is already Persian).
 */
export function refusalMessage(code: string | null | undefined, details: Details | null | undefined, message: string): string {
  if (!code || !Object.hasOwn(REFUSAL_TEXTS, code) || isPersianMessage(message)) return message
  const text = REFUSAL_TEXTS[code as keyof typeof REFUSAL_TEXTS]
  return typeof text === "function" ? text(details ?? {}) : text
}
