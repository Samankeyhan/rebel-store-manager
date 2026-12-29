/**
 * Copy for shared components (components/common, MoneyInput). // NEW file
 */

import { currencyLabel, decimalPlaces, type MoneyInputError } from "../../lib/money.ts"
import type { NavCounter } from "../../lib/nav-counts.ts"
import { formatNumber, toPersianDigits } from "../../lib/persian-numbers.ts"

export const M = {
  previewNoConnection: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  previewFailed: "پیش‌نمایش ساخته نشد. چیزی ذخیره نشده است؛ دوباره تلاش کنید.", // NEW
  previewRetry: "تلاش دوباره", // NEW
  negative: "مبلغ منفی مجاز نیست", // NEW
  get tomanDecimals() {
    return `در ${currencyLabel("TOMAN")} حداکثر یک رقم اعشار مجاز است` // NEW
  },
  get rialDecimal() {
    return `${currencyLabel("RIAL")} عدد صحیح است و اعشار ندارد` // NEW
  },
  get unitDecimals() {
    return `بهای هر واحد به ${currencyLabel()} حداکثر ${toPersianDigits(decimalPlaces(undefined, 1000))} رقم اعشار دارد` // NEW
  },
  tooLarge: "این مبلغ بیش از حد بزرگ است", // NEW
  reenter: "این مبلغ را دوباره وارد کنید.", // NEW
  errorCode: "کد خطا:", // NEW
}

/** The side menu; its items are in lib/nav.ts. */
export const N = {
  menu: "منوی اصلی", // NEW
  menuHelp: "صفحه‌های برنامه", // NEW
  toggleMenu: "باز و بسته کردن منو", // NEW
  /** What a screen reader says for the number beside an item. */
  counters: {
    awaiting: (n: number) => `${formatNumber(n)} سفارش منتظر متریال`, // NEW
    sazito: (n: number) => `${formatNumber(n)} سفارش سازیتو منتظر بررسی`, // NEW
  } satisfies Record<NavCounter, (n: number) => string>,
}

/** The question before stock that waiting orders need is taken (accounting-rules section 25). */
export const W = {
  title: "سفارش‌های در انتظار متریال به این موجودی نیاز دارند", // NEW
  intro: "با این ثبت، موجودی این سفارش‌های قدیمی‌تر کم می‌آید:", // NEW
  row: (needed: string, missing: string, unit: string) => `نیاز ${needed} ${unit}، کمبود ${missing} ${unit}`, // NEW
  piece: "عدد", // NEW
  wait: "ثبت در انتظار متریال", // NEW
  take: "برداشت از موجودی", // NEW
  cancel: "انصراف", // NEW
}

/** The message under a MoneyInput whose text gives no exact Rial amount. */
export function moneyInputMessage(error: MoneyInputError): string {
  return M[error]
}

/** The reason of a discount (components/common/discount-reason.tsx). */
export const DR = {
  label: "دلیل تخفیف", // NEW
  none: "بدون دلیل", // NEW
  other: "سایر…", // NEW
  typedAria: "متن دلیل تخفیف", // NEW
  placeholder: "دلیل را بنویسید", // NEW
  inactive: (name: string) => `${name} (غیرفعال)`, // NEW
  kept: "دلیل فعلی سفارش", // NEW
  type: "نوع تخفیف", // NEW
  typeAmount: "نقدی", // NEW
  typePercent: "درصدی", // NEW
  loadFailed: "فهرست دلایل بارگذاری نشد؛ می‌توانید دلیل را در «سایر» بنویسید.", // NEW
}

const NAME_TAKEN_BY: Record<string, string> = {
  product: "محصولی", // NEW
  material: "متریالی", // NEW
  supplier: "تأمین‌کننده‌ای", // NEW
  partner: "شریکی", // NEW
  category: "دسته‌ای", // NEW
  payment_method: "روش پرداختی", // NEW
  packaging_kit: "کیتی", // NEW
  expense_category: "دسته هزینه‌ای", // NEW
  discount_reason: "دلیل تخفیفی", // NEW
}

/** The message under a name field when the name (or a spelling variant of it) is already taken. */
export function nameDuplicateMessage(entity: string | null): string {
  const what = (entity != null && NAME_TAKEN_BY[entity]) || "موردی" // NEW
  return `${what} با این نام (یا نوشتاری مشابه، مثلاً «ي» و «ی») از قبل وجود دارد. نام دیگری انتخاب کنید.` // NEW
}

/** Row actions and the delete confirmation shared by the expenses and postage screens. */
export const RowActions = {
  menuAria: "عملیات ردیف", // NEW
  edit: "ویرایش", // NEW
  remove: "حذف", // NEW
  cancel: "انصراف", // NEW
  deleting: "در حال حذف…", // NEW
  deleteNote: "حذف دائمی است و برگرداندن ندارد؛ فقط سابقهٔ آن در گزارش تغییرات می‌ماند.", // NEW
}

/** The warning while the chosen day is inside a closed period (accounting-rules section 11). Days are formatted Jalali days. */
export function closedPeriodWarning(start: string, end: string): string {
  return `این روز در دورهٔ بسته‌شدهٔ ${start} تا ${end} است؛ ثبت آن سود آن دوره را تغییر می‌دهد` // NEW
}

/** The same for a consignment sale, which is refused on a closed day (section 24). */
export function closedPeriodSaleMessage(start: string, end: string): string {
  return `این روز در دورهٔ بسته‌شدهٔ ${start} تا ${end} است؛ فروش امانی در روز بسته‌شده ثبت نمی‌شود. روز دیگری انتخاب کنید.` // NEW
}

/**
 * The refusal for a change or delete on a closed day (409 PERIOD_CLOSED).
 * `periodEnd` is a formatted Jalali day. Reopening the latest closing («شرکا» → «بستن دوره») moves the lock back.
 */
export function closedDayMessage(periodEnd: string): string {
  return `این روز در دورهٔ بسته‌شده تا تاریخ ${periodEnd} است؛ مبلغ یا تاریخ آن را نمی‌شود تغییر داد و خودِ ردیف را هم نمی‌شود حذف کرد.` // NEW
}
