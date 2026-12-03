import { formatJalali } from "@/lib/jalali"
import { formatNumber, formatQuantity } from "@/lib/persian-numbers"
import type { FulfilRefusal } from "@/lib/awaiting"

const unitName = (unit: string) => (unit === "piece" ? "عدد" : unit)

/** Copy of the «در انتظار متریال» screens (accounting-rules section 25). */
export const A = {
  // page
  pageTitle: "در انتظار متریال", // NEW
  pageSubtitle: "فروش‌های ثبت‌شده و پرداخت‌شده که هنوز موجودی‌شان کم نشده است.", // NEW
  tabOrders: "سفارش‌ها", // NEW
  tabShopping: "فهرست خرید", // NEW
  summaryCount: "سفارش در انتظار", // NEW
  summaryOldest: "قدیمی‌ترین", // NEW
  summaryHeld: "پول دریافت‌شده", // NEW
  summaryHeldNote: "مبلغ سفارش‌های پرداخت‌شده منهای کارمزد؛ این پول است، سود نیست.", // NEW
  days: (n: number) => (n === 0 ? "امروز" : `${formatNumber(n)} روز`), // NEW
  daysWaiting: "مدت انتظار", // NEW
  canSend: "قابل ارسال", // NEW
  cannotSend: "موجودی کافی نیست", // NEW
  shortOf: "کمبود", // NEW
  missingRow: (name: string, missing: number, unit: string) => `${name}: ${formatQuantity(missing)} ${unitName(unit)}`, // NEW
  problemNoCost: "بهای یکی از کالاها ثبت نشده؛ تا بها وارد نشود «ساخت و ارسال» ممکن نیست.", // NEW
  problemNoRecipe: "دستور ساخت یکی از کالاها پاک شده؛ تا دستور ساخت نباشد «ساخت و ارسال» ممکن نیست.", // NEW
  fulfil: "ساخت و ارسال", // NEW
  fulfilSelected: (n: number) => `ساخت و ارسال ${formatNumber(n)} سفارش`, // NEW
  selectAll: "انتخاب سفارش‌های قابل ارسال", // NEW
  selectNone: "لغو انتخاب", // NEW
  selectedCount: (n: number) => `${formatNumber(n)} سفارش انتخاب شده`, // NEW
  suggestionNote:
    "پیشنهاد: سفارش‌ها از قدیمی‌ترین بررسی می‌شوند و هر سفارشی که با موجودی باقی‌مانده بسازد علامت «قابل ارسال» می‌گیرد؛ تصمیم نهایی با سرور است.", // NEW
  unsuggested: (n: number) => `${formatNumber(n)} سفارش از انتخاب‌ها علامت «قابل ارسال» ندارد؛ اگر موجودی کافی نباشد، سرور آن‌ها را نمی‌سازد.`, // NEW
  tooMany: (max: number) => `حداکثر ${formatNumber(max)} سفارش را می‌توان یکجا ساخت.`, // NEW
  openOrder: "مشاهدهٔ سفارش", // NEW
  empty: "سفارشی در انتظار متریال نیست.", // NEW
  emptyBody: "وقتی موجودی برای فروشی کافی نباشد، آن را در «ثبت فروش» به‌صورت «در انتظار متریال» ثبت کنید.", // NEW
  loadError: "فهرست سفارش‌های در انتظار بارگذاری نشد.", // NEW
  retry: "تلاش دوباره", // NEW
  // shopping list
  shopNeeded: "لازم", // NEW
  shopInStock: "موجودی", // NEW
  shopToBuy: "باید خرید", // NEW
  shopToMin: "تا حداقل موجودی", // NEW
  shopOrders: "سفارش‌ها", // NEW
  shopNoCost: "بها ثبت نشده", // NEW
  shopCovered: "موجودی کافی است", // NEW
  shopEmpty: "چیزی برای خرید نیست.", // NEW
  shopNote: "جمع نیاز همهٔ سفارش‌های در انتظار منهای موجودی فعلی. خدمت‌ها موجودی ندارند و در فهرست نیستند.", // NEW
  shopMin: (n: number) => `حداقل ${formatQuantity(n)}`, // NEW
  shopKindProduct: "کالا", // NEW
  shopKindMaterial: "متریال", // NEW
  // dashboard card
  cardLink: "فهرست سفارش‌ها", // NEW
  cardNote: "الان؛ نه دورهٔ انتخاب‌شده. این سفارش‌ها هنوز در گزارش‌ها نیستند.", // NEW
  cardCanSend: (n: number) => `${formatNumber(n)} سفارش با موجودی فعلی قابل ارسال`, // NEW
  cardDays: (n: number) => `${A.days(n)} در انتظار`, // NEW
  cardHeldNote: "پول است، سود نیست", // NEW
  // banner on the order page
  bannerTitle: "این سفارش در انتظار متریال است", // NEW
  bannerBody:
    "پرداخت و فروش ثبت شده، اما موجودی کم نشده و سفارش هنوز در هیچ گزارشی حساب نمی‌شود. بهای تمام‌شده، بسته‌بندی و پست هنگام «ساخت و ارسال» ثبت می‌شود.", // NEW
  bannerMade: (when: string) => `زمان فروش: ${when}`, // NEW
  openList: "همهٔ سفارش‌های در انتظار", // NEW
  bannerFits: "با موجودی فعلی ساخته می‌شود.", // NEW
  bannerShort: "با موجودی فعلی ساخته نمی‌شود؛ کمبود:", // NEW
  // dialog
  dlgTitle: (n: number) => (n === 1 ? "ساخت و ارسال سفارش" : `ساخت و ارسال ${formatNumber(n)} سفارش`), // NEW
  dlgSubtitle: "موجودی همین حالا به بهای امروز کم می‌شود و سفارش در گزارش‌ها حساب می‌شود.", // NEW
  dlgDay: "تاریخ ثبت در گزارش‌ها", // NEW
  dlgDayHelp: "سفارش در همین روز به فروش و سود اضافه می‌شود؛ روز فروش در خود سفارش می‌ماند.", // NEW
  dlgToday: "امروز", // NEW
  dlgConfirm: "ساخت و ارسال", // NEW
  dlgLoading: "در حال محاسبه…", // NEW
  dlgPreviewNote: "پیش‌نمایش: همین محاسبه هنگام تأیید انجام می‌شود (بهای امروز).", // NEW
  dlgFromStock: (qty: number, from: number, make: number) =>
    make > 0
      ? `${formatNumber(qty)} عدد: ${formatNumber(from)} از موجودی، ${formatNumber(make)} ساخته می‌شود`
      : `${formatNumber(qty)} عدد از موجودی`, // NEW
  dlgMaterials: "کم می‌شود از موجودی", // NEW
  dlgMaterialRow: (name: string, qty: number, unit: string) => `${name}: ${formatQuantity(qty)} ${unitName(unit)}`, // NEW
  dlgReasonProduction: "ساخت", // NEW
  dlgReasonPackaging: "بسته‌بندی", // NEW
  figCogs: "بهای تمام‌شده", // NEW
  figPackaging: "بسته‌بندی", // NEW
  figPostage: "پست (برآورد امروز)", // NEW
  figFee: "کارمزد", // NEW
  figTotal: "مبلغ مشتری", // NEW
  figProfit: "سود", // NEW
  doneToast: (n: number) => `${formatNumber(n)} سفارش ساخته و در گزارش‌ها ثبت شد`, // NEW
  failedGeneric: "ساخت و ارسال انجام نشد؛ دوباره تلاش کنید.", // NEW
}

/** The Persian text of a refused fulfilment (or a preview blocker). */
export function refusalText(r: FulfilRefusal): string {
  switch (r.kind) {
    case "short": {
      const rows = r.orders.map(
        (o) => `${o.invoice ?? ""}: ${o.shortages.map((s) => A.missingRow(s.name, s.missing, s.unit)).join("، ")}`
      )
      return `موجودی هنوز کافی نیست؛ چیزی تغییر نکرد. کمبود به ترتیب قدیمی‌ترین: ${rows.join(" — ")}`
    }
    case "notAwaiting":
      return "یکی از سفارش‌ها دیگر در انتظار متریال نیست (ساخته یا باطل شده)؛ فهرست را دوباره بخوانید."
    case "voided":
      return "یکی از سفارش‌ها باطل شده است."
    case "future":
      return "تاریخ ثبت در گزارش‌ها نمی‌تواند در آینده باشد."
    case "beforeOrder":
      return `تاریخ ثبت در گزارش‌ها پیش از روز فروش ${r.orderDay ? formatJalali(r.orderDay, "yyyy/MM/dd") : ""} است.`
    case "closed":
      return `این روز در تقسیم سود بسته شده است${r.periodEnd ? ` (تا ${formatJalali(r.periodEnd, "yyyy/MM/dd")})` : ""}؛ روزی پس از آن را انتخاب کنید.`
    case "noCost":
      return `بهای «${r.productName ?? ""}» ثبت نشده؛ ابتدا بها را وارد کنید.`
    case "noRecipe":
      return `«${r.productName ?? ""}» دستور ساخت ندارد.`
    default:
      return A.failedGeneric
  }
}
