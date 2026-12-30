import type { SazitoIssue, SazitoOrder } from "@/lib/api"
import { formatMoney } from "@/lib/money"
import { formatNumber } from "@/lib/persian-numbers"
import { httpStatus } from "@/lib/sazito"

/** The queue («از سازیتو» on the orders page). Facts from accounting-rules section 29. */
export const Q = {
  tabsAria: "سفارش‌ها یا سفارش‌های رسیده از سازیتو", // NEW
  tabOrders: "سفارش‌ها", // NEW
  tabSazito: (n: number) => (n > 0 ? `از سازیتو (${formatNumber(n)})` : "از سازیتو"), // NEW
  subtitle: "سفارش‌های سایت این‌جا منتظر می‌مانند و تا «تأیید و ثبت» در فروش، موجودی و گزارش‌ها نمی‌آیند.", // NEW

  viewsAria: "کدام سفارش‌های سازیتو", // NEW
  viewWaiting: (n: number) => (n > 0 ? `منتظر بررسی (${formatNumber(n)})` : "منتظر بررسی"), // NEW
  viewConfirmed: "ثبت‌شده", // NEW
  viewIgnored: "کنارگذاشته", // NEW

  loading: "در حال خواندن سفارش‌های سازیتو", // NEW
  errorTitle: "سفارش‌های سازیتو خوانده نشد", // NEW
  errorBody: "اتصال را بررسی کنید و دوباره امتحان کنید.", // NEW
  retry: "تلاش دوباره", // NEW
  close: "بستن", // NEW
  emptyWaiting: "سفارشی منتظر بررسی نیست", // NEW
  emptyWaitingBody: "سفارش تازهٔ سایت خودش این‌جا می‌آید.", // NEW
  emptyConfirmed: "هنوز سفارشی از سازیتو ثبت نشده است", // NEW
  emptyIgnored: "سفارشی کنار گذاشته نشده است", // NEW
  more: (n: number) => `نمایش ${formatNumber(n)} سفارش دیگر`, // NEW

  pull: "دریافت الآن", // NEW
  pulling: "در حال دریافت…", // NEW
  pullFailed: "درخواست دریافت فرستاده نشد. دوباره امتحان کنید.", // NEW
  lastRead: (when: string) => `آخرین دریافت: ${when}`, // NEW
  neverRead: "هنوز چیزی از سازیتو دریافت نشده است.", // NEW
  notSetUp: "اتصال به سازیتو هنوز روی سرور راه‌اندازی نشده است؛ سفارش تازه‌ای نمی‌آید.", // NEW
  noStart: "زمان شروع دریافت تعیین نشده است؛ تا آن وقت سفارشی نمی‌آید.", // NEW
  toConnection: "تنظیمات سازیتو", // NEW

  cancelledAfter: "بعد از ثبت، در سازیتو لغو شد", // NEW
  changedAfter: "بعد از ثبت، در سازیتو تغییر کرد", // NEW
  ignoredChanged: "این سفارشِ کنارگذاشته در سازیتو تغییر کرد", // NEW
  changedHelp: "سفارشِ ثبت‌شده خودبه‌خود عوض نمی‌شود. اگر لازم است اول همان را درست کنید، بعد «بررسی شد» را بزنید.", // NEW
  changedHelpIgnored: "اگر حالا باید ثبت شود، آن را برگردانید؛ وگرنه «بررسی شد» را بزنید.", // NEW
  before: "قبل", // NEW
  after: "بعد", // NEW
  none: "—",
  added: "نبود", // NEW
  removed: "حذف شد", // NEW
  each: (price: string) => `هر عدد ${price}`, // NEW
  noFigures: "مبلغ و کالاها فرقی نکرده‌اند.", // NEW
  handled: "بررسی شد", // NEW
  handledDone: (number: string) => `سفارش ${number} بررسی شد.`, // NEW
  openOrder: "دیدن سفارش در برنامه", // NEW

  orderNumber: (number: string) => `سفارش ${number}`, // NEW
  noName: "بدون نام", // NEW
  clean: "آمادهٔ ثبت", // NEW
  look: "نیاز به بررسی", // NEW
  edited: "در سازیتو ویرایش شده", // NEW
  items: "کالاها", // NEW
  quantity: (n: number) => `${formatNumber(n)} عدد`, // NEW
  unmapped: "محصولش در برنامه مشخص نیست", // NEW
  shipping: "ارسال", // NEW
  total: "جمع", // NEW
  payment: "پرداخت", // NEW
  paid: "پرداخت شده", // NEW
  paymentWaits: "در انتظار تأیید", // NEW
  notPaid: "پرداخت نشده", // NEW
  customerSays: "توضیح مشتری", // NEW
  shopNote: "یادداشت فروشگاه در سازیتو", // NEW

  blocksTitle: "هنوز نمی‌شود ثبت کرد", // NEW
  toMapping: "مشخص‌کردن محصول", // NEW
  kit: "بسته‌بندی", // NEW
  kitPick: "بسته‌بندی را انتخاب کنید", // NEW
  kitNone: "بدون بسته‌بندی", // NEW
  kitSuggested: "پیشنهاد، از روی بسته‌بندی سفارش‌های قبلی سایت با همین تعداد کالا", // NEW
  method: "روش پرداخت", // NEW
  methodPick: "روش پرداخت را انتخاب کنید", // NEW
  reason: "دلیل تخفیف", // NEW
  reasonPick: "دلیل تخفیف را انتخاب کنید", // NEW
  saleReason: "دلیل قیمت حراج", // NEW
  saleReasonPick: "دلیل قیمت حراج را انتخاب کنید", // NEW
  saleReasonHelp: (amount: string) => `کالاها ${amount} ارزان‌تر از قیمت اصلی فروخته شده‌اند و سازیتو دلیلش را نمی‌گوید.`, // NEW

  confirm: "تأیید و ثبت", // NEW
  confirming: "در حال ثبت…", // NEW
  confirmed: (number: string) => `سفارش ${number} ثبت شد.`, // NEW
  confirmedWaiting: (number: string) => `سفارش ${number} در انتظار متریال ثبت شد.`, // NEW
  left: (what: string) => `مانده: ${what}`, // NEW
  leftNames: {
    KIT: "انتخاب بسته‌بندی", // NEW
    PAYMENT_METHOD: "انتخاب روش پرداخت", // NEW
    DISCOUNT_REASON: "انتخاب دلیل تخفیف", // NEW
    SALE_REASON: "انتخاب دلیل قیمت حراج", // NEW
    PAID_DIFFERENT: "تأیید تفاوت مبلغ", // NEW
    ADJUSTMENT: "تأیید تعدیل پرداخت", // NEW
    MAYBE_TYPED: "پاسخ به «شاید قبلاً ثبت شده»", // NEW
  } as Record<string, string>,
  stale: {
    SAZITO_ORDER_CHANGED: (n: string) => `سفارش ${n} همین حالا در سازیتو تغییر کرد و کاری انجام نشد. نسخهٔ تازه را ببینید و دوباره تصمیم بگیرید.`, // NEW
    SAZITO_ORDER_WRONG_STATE: (n: string) => `برای سفارش ${n} قبلاً تصمیم گرفته شده بود (شاید در صفحه یا دستگاه دیگری)؛ چیزی دوباره ثبت نشد.`, // NEW
    SAZITO_ORDER_BLOCKED: (n: string) => `سفارش ${n} هنوز قابل ثبت نیست؛ مورد تازه‌ای پیدا شده که روی کارت نوشته شده است.`, // NEW
  },
  inSazito: "در سازیتو:", // NEW
  monthSettled:
    "ثبت نشد: پرداخت‌های این روش در ماهِ این سفارش قبلاً تسویه شده است. اگر سفارش را همان موقع دستی ثبت کرده‌اید، «قبلاً دستی ثبت شده» را بزنید و آن را وصل کنید.", // NEW
  statusUnknown: "وضعیت ناشناخته", // NEW
  gatewayUnnamed: "درگاه بی‌نام", // NEW

  link: "قبلاً دستی ثبت شده", // NEW
  linkTitle: "وصل‌کردن به سفارشِ ثبت‌شده", // NEW
  linkBody: "فروش تازه‌ای ثبت نمی‌شود. آن سفارش شمارهٔ سازیتو را می‌گیرد و اگر تلفن و شهر نداشت، از این‌جا پر می‌شود؛ مبلغ و تاریخش عوض نمی‌شود.", // NEW
  linkPick: "سفارش را انتخاب کنید", // NEW
  linkSearch: "جست‌وجوی سفارش با نام یا شماره", // NEW
  linkEmpty: "سفارش دستیِ سایت در این بازه نیست.", // NEW
  linkNoMatch: (q: string) => `سفارشی با «${q}» پیدا نشد.`, // NEW
  linkDiffers: (mine: string, theirs: string) => `مبلغ‌ها یکی نیست: سازیتو ${mine}، سفارش انتخاب‌شده ${theirs}. مطمئن شوید همان سفارش است.`, // NEW
  linkGo: "وصل کن", // NEW
  linkThis: "همین است، وصل کن", // NEW
  linked: (number: string) => `سفارش ${number} به سفارش موجود وصل شد.`, // NEW
  linkedMark: "وصل‌شده به سفارش دستی", // NEW
  linkLoadError: "فهرست سفارش‌ها خوانده نشد.", // NEW

  ignore: "کنار گذاشتن", // NEW
  ignoreTitle: "کنار گذاشتن سفارش", // NEW
  ignoreBody: "این سفارش ثبت نمی‌شود و از فهرست انتظار بیرون می‌رود. هر وقت خواستید می‌شود آن را برگرداند.", // NEW
  ignoreReason: "دلیل", // NEW
  ignoreReasons: ["سفارش آزمایشی است", "تکراری است", "مشتری منصرف شد"], // NEW
  ignored: (number: string) => `سفارش ${number} کنار گذاشته شد.`, // NEW

  putBack: "برگرداندن به صف", // NEW
  putBackDone: (number: string) => `سفارش ${number} دوباره منتظر بررسی است.`, // NEW
  voided: "سفارشِ برنامه باطل شده", // NEW
  by: (who: string, when: string) => `${who} · ${when}`,
}

/** Sazito's own names of its statuses. */
export const SAZITO_STATUS: Record<string, string> = {
  started: "در انتظار", // NEW
  shipping: "در حال آماده‌سازی", // NEW
  shipped: "ارسال‌شده", // NEW
  complete: "تکمیل‌شده", // NEW
  cancelled: "لغوشده", // NEW
  failed: "ناموفق", // NEW
}

export const FIELD_NAMES: Record<string, string> = {
  is_cancelled: "وضعیت سفارش", // NEW
  is_paid: "پرداخت", // NEW
  customer_name: "نام مشتری", // NEW
  phone: "تلفن", // NEW
  city: "شهر", // NEW
  province: "استان", // NEW
  comment: "توضیح مشتری", // NEW
  codes: "کد تخفیف", // NEW
  payment_codes: "درگاه پرداخت", // NEW
  net: "جمع کالاها", // NEW
  discount: "تخفیف", // NEW
  credit: "اعتبار", // NEW
  coupon: "کوپن", // NEW
  shipping: "هزینهٔ ارسال", // NEW
  vat: "مالیات", // NEW
  adjustment: "تعدیل پرداخت", // NEW
  total: "جمع سفارش", // NEW
  paid: "پرداخت‌شده", // NEW
}

/** A yes/no field of an order in words: [no, yes]. */
export const FLAG_WORDS: Record<string, readonly [string, string]> = {
  is_cancelled: ["برقرار", "لغوشده"], // NEW
  is_paid: ["پرداخت نشده", "پرداخت شده"], // NEW
}

export const paymentWaits = (order: SazitoOrder) => order.snapshot.payments.some((p) => p.status === "waiting_for_approval")

/** Why the order cannot be recorded as it is, or what the manager says yes to: one sentence that says what to do. */
export function issueText(code: SazitoIssue["code"], order: SazitoOrder): string {
  const s = order.snapshot
  switch (code) {
    case "CANCELLED":
      return "این سفارش در سازیتو لغو شده است. می‌شود آن را کنار گذاشت." // NEW
    case "NOT_PAID":
      return paymentWaits(order)
        ? "پرداخت منتظر تأیید است. اول آن را در سازیتو تأیید کنید؛ با دریافت بعدی این‌جا هم باز می‌شود." // NEW
        : "پرداختی برای این سفارش در سازیتو ثبت نشده است." // NEW
    case "UNKNOWN_STATUS":
      return "وضعیت این سفارش در سازیتو برای برنامه ناشناخته است. به پشتیبان برنامه خبر دهید." // NEW
    case "TOTALS":
      return "جمع کالاها، تخفیف و ارسال با جمع سفارش در سازیتو یکی نیست. سفارش را در سازیتو بررسی کنید." // NEW
    case "VAT":
      return `این سفارش ${formatMoney(s.vat)} مالیات دارد و برنامه مالیات ثبت نمی‌کند.` // NEW
    case "DISCOUNT_TOO_LARGE":
      return "تخفیف از جمع کالاها بیشتر است و از هزینهٔ ارسال تخفیف ثبت نمی‌شود." // NEW
    case "PRODUCT_UNMAPPED":
      return "معلوم نیست بعضی از کالاها کدام محصولِ برنامه‌اند." // NEW
    case "PRODUCT_INACTIVE":
      return "محصول بعضی از کالاها در برنامه بایگانی شده است. آن را فعال کنید یا محصول دیگری انتخاب کنید." // NEW
    case "PAID_DIFFERENT": {
      const owes = s.total - s.paid
      const what = `مشتری ${formatMoney(s.paid)} پرداخته ولی جمع سفارش ${formatMoney(s.total)} است؛ `
      return owes > 0
        ? `${what}${formatMoney(owes)} بدهکار است.` // NEW
        : `${what}${formatMoney(-owes)} باید به او برگردد.` // NEW
    }
    case "ADJUSTMENT":
      return `سازیتو برای پرداخت این سفارش ${formatMoney(s.adjustment)} تعدیل نوشته است. مبلغ‌ها را نگاه کنید.` // NEW
    case "MAYBE_TYPED":
      return "شاید این سفارش قبلاً دستی ثبت شده باشد؛ همین مشتری در همان روزها این سفارش‌ها را دارد:" // NEW
    default:
      return Q.look
  }
}

/** What the tick beside an ACCEPT question says. */
export const ACCEPT_TEXT: Record<string, string> = {
  PAID_DIFFERENT: "می‌دانم؛ با جمع تازه ثبت شود", // NEW
  ADJUSTMENT: "دیدم؛ ثبت شود", // NEW
  MAYBE_TYPED: "نه، سفارش جداگانه‌ای است", // NEW
}

/** Why the last read of Sazito failed, in words. */
export const readError = (code: string): string => C.errors[code] ?? C.errorOther(httpStatus(code))

/** «سازیتو» in the settings. */
export const C = {
  title: "سازیتو", // NEW
  caption: "اتصال به سایت، محصول‌ها، کدهای تخفیف و درگاه‌ها", // NEW
  loading: "در حال خواندن…", // NEW
  error: "تنظیمات سازیتو خوانده نشد.", // NEW
  toQueue: "سفارش‌های رسیده از سازیتو", // NEW

  connection: "اتصال", // NEW
  setUp: "کلید سازیتو روی سرور", // NEW
  webhook: "خبر فوری سازیتو (وب‌هوک)", // NEW
  ready: "آماده", // NEW
  notReady: "تنظیم نشده", // NEW
  serverOnly: "کلید و رمزِ وب‌هوک فقط روی سرور وارد می‌شوند، نه این‌جا.", // NEW
  lastRead: "آخرین دریافت", // NEW
  lastWebhook: "آخرین خبر فوری", // NEW
  nextRead: "دریافت بعدی", // NEW
  nextIn: (seconds: number) => (seconds < 90 ? "تا یک دقیقهٔ دیگر" : `حدود ${formatNumber(Math.round(seconds / 60))} دقیقهٔ دیگر`), // NEW
  never: "هنوز نبوده", // NEW
  errorAt: (when: string) => `آخرین دریافت در ${when} ناموفق بود`, // NEW
  errors: {
    KEY_REFUSED: "سازیتو کلید را نپذیرفت؛ کلید روی سرور باید دوباره وارد شود.", // NEW
    RATE_LIMITED: "سازیتو خواسته کمی صبر کنیم؛ خودش دوباره امتحان می‌شود.", // NEW
    UNREACHABLE: "سازیتو در دسترس نبود؛ خودش دوباره امتحان می‌شود.", // NEW
    BAD_ANSWER: "پاسخ سازیتو قابل خواندن نبود.", // NEW
  } as Record<string, string>,
  errorOther: (status: number | null) =>
    status == null ? "سازیتو خطا داد؛ خودش دوباره امتحان می‌شود." : `سازیتو خطای ${formatNumber(status)} داد؛ خودش دوباره امتحان می‌شود.`, // NEW
  unreadable: (ids: string) => `این سفارش‌های سازیتو خوانده نشدند و در صف نیستند: ${ids}`, // NEW

  start: "شروع دریافت", // NEW
  startHelp: "فقط سفارش‌هایی می‌آیند که از این زمان به بعد در سایت ثبت شده‌اند.", // NEW
  startNone: "تعیین نشده؛ هیچ سفارشی دریافت نمی‌شود.", // NEW
  startDay: "روز", // NEW
  startTime: "ساعت", // NEW
  startTimeHint: "مثلاً ۰۹:۰۰", // NEW
  startTimeBad: "ساعت را مثل ۰۹:۳۰ بنویسید.", // NEW
  startSave: "ذخیرهٔ زمان شروع", // NEW
  startSaved: "زمان شروع ذخیره شد.", // NEW

  products: "محصول‌ها", // NEW
  productsHelp: "هر کالای سازیتو کدام محصول برنامه است. فقط کالاهایی این‌جا هستند که در سفارش‌های رسیده بوده‌اند.", // NEW
  productsEmpty: "هنوز کالایی از سازیتو نیامده است.", // NEW
  productsLeft: (n: number) => (n > 0 ? `${formatNumber(n)} کالا منتظر انتخاب محصول` : "همهٔ کالاها محصول دارند"), // NEW
  productPick: "محصول برنامه را انتخاب کنید", // NEW
  productSearch: "جست‌وجوی محصول", // NEW
  productNone: "محصولی در برنامه نیست.", // NEW
  productNoMatch: (q: string) => `محصولی با «${q}» پیدا نشد.`, // NEW
  suggested: "پیشنهاد: هم‌نام است", // NEW
  accept: "تأیید", // NEW
  save: "ذخیره", // NEW
  productArchived: "این محصول بایگانی شده است", // NEW
  unmap: "برداشتن انتخاب", // NEW
  productUnmapped: (title: string) => `«${title}» دوباره منتظر انتخاب محصول است.`, // NEW
  productSaved: (title: string) => `محصولِ «${title}» مشخص شد.`, // NEW
  showMapped: (n: number) => `نمایش ${formatNumber(n)} کالای مشخص‌شده`, // NEW
  hideMapped: "بستن کالاهای مشخص‌شده", // NEW

  discounts: "تخفیف‌ها", // NEW
  discountsHelp: "هر کد تخفیف سازیتو با چه دلیلی ثبت شود.", // NEW
  codesEmpty: "هنوز کد تخفیفی در سفارش‌ها نیامده است.", // NEW
  credit: "اعتبار مشتری", // NEW
  sale: "پیشنهاد دلیل برای قیمت حراج", // NEW
  saleHelp: "دلیل قیمت حراج برای هر سفارش پرسیده می‌شود؛ این فقط دکمهٔ پیشنهادیِ روی کارت است و خودبه‌خود ثبت نمی‌شود.", // NEW
  reasonNone: "هنگام تأیید پرسیده شود", // NEW
  saleNone: "بدون پیشنهاد", // NEW
  payments: "درگاه‌های پرداخت", // NEW
  paymentsHelp: "پرداختِ هر درگاه با کدام روش پرداخت ثبت شود.", // NEW
  paymentsEmpty: "هنوز درگاهی در سفارش‌ها نیامده است.", // NEW
  saved: "ذخیره شد.", // NEW
  gone: "گزینهٔ غیرفعال", // NEW
}
