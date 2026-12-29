/**
 * Persian copy for the dashboard (design/screens/01-dashboard.md §2),
 * verbatim where the design has the string. Strings marked NEW are not in the
 * design: they cover the period selector, states the design didn't draw
 * (profitable / break-even shipping, a per-card error), and replace design
 * copy that would be untrue against the live backend (no month-over-month
 * deltas; products have no minimum stock, only materials do).
 */

import { SHOP_NAME } from "@/lib/brand"
import { currencyLabel } from "@/lib/money"
import { toPersianDigits } from "@/lib/persian-numbers"

const fa = toPersianDigits

export const D = {
  // ── header ──
  newSale: "ثبت فروش",
  newPurchase: "ثبت خرید", // NEW (quick action)
  newProduction: "ثبت تولید", // NEW (quick action)
  quickActionsAria: "اقدام‌های سریع", // NEW
  periodAria: "بازه گزارش", // NEW
  periodToday: "امروز", // NEW
  periodLast7: "۷ روز اخیر", // NEW
  periodLast30: "۳۰ روز اخیر", // NEW
  periodThisMonth: "این ماه", // NEW
  periodLastMonth: "ماه گذشته", // NEW
  periodCustom: "بازه دلخواه", // NEW
  periodRange: (from: string, to: string) => `${from} تا ${to}`, // NEW

  // The period as it reads after a KPI label: «درآمد این ماه».
  periodWord: {
    today: "امروز",
    last7: "۷ روز اخیر",
    last30: "۳۰ روز اخیر", // NEW
    thisMonth: "این ماه",
    lastMonth: "ماه گذشته",
    custom: "بازه انتخابی",
  } as const, // NEW (all but «این ماه»)

  // ── KPIs ──
  kpiAria: "شاخص‌های کلیدی",
  kpiRevenue: (period: string) => `درآمد ${period}`,
  kpiNet: (period: string) => `سود خالص ${period}`,
  kpiOrders: (period: string) => `سفارش‌های ${period}`,
  get unit() {
    return currencyLabel()
  },
  orderUnit: "سفارش",
  revenueCaption: (items: string, shipping: string) => `کالا ${items} · ارسال ${shipping}`, // NEW (replaces the delta)
  margin: (pct: string) => `حاشیه سود ${pct}`,
  ordersExcluded: "بدون پیش‌نویس، لغوشده و مرجوعی", // NEW (tooltip)
  ordersExcludedAria: "کدام سفارش‌ها شمرده می‌شوند", // NEW
  channelCount: (n: number, name: string) => `${fa(n)} ${name}`, // NEW
  nil: "—",
  unavailable: "در دسترس نیست",
  retry: "تلاش دوباره",
  retryAria: (what: string) => `تلاش دوباره: ${what}`, // NEW

  // ── purchases & costs (NEW card: not in the design) ──
  costsTitle: "خرید و هزینه‌ها", // NEW
  costsOperating: "هزینه‌های عملیاتی", // NEW
  costsMaterials: "خرید متریال", // NEW
  costsServices: "خرید خدمت", // NEW
  costsProducts: "خرید محصول آماده", // NEW
  costsPostage: "هزینه پست پرداخت‌شده", // NEW
  costsCount: (n: number) => `(${fa(n)})`, // NEW
  costsNote: "خرید متریال و محصول، موجودی می‌شود و مستقیماً در سود و زیان نمی‌آید", // NEW
  costsLinkAria: (what: string) => `مشاهده ${what} در این بازه`, // NEW

  // ── shipping economics ──
  shipTitle: (period: string) => `اقتصاد ارسال ${period}`,
  shipCaption: (n: number, range: string) => `${fa(n)} سفارش ارسالی · ${range}`,
  shipCaptionMobile: (n: number) => `${fa(n)} سفارش ارسالی`,
  shipCaptionHelp: "سفارش‌های کانال‌هایی که هزینه پست دارند، بدون پیش‌نویس، لغوشده و مرجوعی.", // NEW
  badgeLoss: "زیان‌ده",
  badgeEven: "سربه‌سر", // NEW
  badgeProfit: "سودده", // NEW
  figCharged: "دریافتی از مشتری",
  figPackaging: "هزینه بسته‌بندی",
  figPostage: "هزینه پست (تخمینی)",
  figResult: "نتیجه هر سفارش",
  get perOrder() {
    return `${currencyLabel()} برای هر سفارش`
  },
  postageRateCaption: "جمع پرداختی ÷ جمع سفارش‌ها",
  postageRateNote: "نرخ فعلی هر مرسوله", // NEW
  get resultLoss() {
    return `${currencyLabel()} زیان`
  },
  get resultProfit() {
    return `${currencyLabel()} سود` // NEW
  },
  periodSum: (v: string) => `جمع بازه: ${v}`, // NEW (design: «جمع ماه:»; the period can be any range)
  periodSumLabel: "جمع نتیجه بازه", // NEW (design: «جمع زیان ماه»)
  /** Both arguments are formatMoney strings (number and unit). */
  barsAria: (charged: string, cost: string) => `مقایسه دریافتی ${charged} با هزینه ${cost} در این بازه`, // NEW wording
  barCharged: "دریافتی",
  barCost: "هزینه",
  barPackaging: "بسته‌بندی",
  barPostage: "پست",
  barShortfall: "کسری",
  breakEven: (gap: string) =>
    `برای سربه‌سر شدن، هزینه ارسال دریافتی هر سفارش باید دست‌کم ${gap} بیشتر باشد، یا هزینه بسته‌بندی و پست هر سفارش همین‌قدر کمتر شود.`, // NEW wording (no target sum); gap is a formatMoney string
  breakEvenLink: "هزینه‌های ارسال",
  paidSoFar: "پرداخت‌شده تاکنون", // NEW
  unpaidNote: "بخشی از هزینه پست این بازه هنوز پرداخت یا ثبت نشده", // NEW
  shipEmptyTitle: "هنوز سفارش ارسالی ندارید",
  shipEmptyBody:
    "پس از ثبت اولین سفارش وب‌سایت یا اینستاگرام، این‌جا می‌بینید هزینه ارسال دریافتی چقدر از هزینه بسته‌بندی و پست را پوشش می‌دهد.",
  shipEmptyPeriodTitle: "در این بازه سفارش ارسالی ثبت نشده", // NEW
  shipEmptyPeriodBody: "در این بازه سفارشی از کانال‌هایی که هزینه پست دارند ثبت نشده است.", // NEW
  shipErrorTitle: "اقتصاد ارسال بارگذاری نشد", // NEW

  // ── stock warnings: out-of-stock products; low-stock materials (db/materials.py rule) ──
  stockTitle: "هشدار کمبود موجودی",
  stockBadge: (n: number) => `${fa(n)} مورد`,
  stockTabProducts: "محصولات",
  stockTabMaterials: "متریال",
  stockTabsAria: "نوع کالا", // NEW
  stockOut: "ناموجود",
  stockLow: "کم‌موجودی", // NEW
  /** Both arguments are formatQuantity strings; unit is the material's unit. */
  stockOfMin: (stock: string, min: string, unit: string) => `موجودی ${stock} از حداقل ${min} ${unit}`,
  stockMore: (n: number) => `و ${fa(n)} مورد دیگر`, // NEW
  stockAll: "مشاهده همه در محصولات و متریال",
  stockEmptyTitle: "کمبودی وجود ندارد",
  stockEmptyBody: "هیچ محصول فعالی ناموجود نیست و هیچ متریالی کم‌موجود یا ناموجود نیست.", // NEW
  stockEmptyTab: { products: "هیچ محصول فعالی ناموجود نیست.", materials: "هیچ متریالی کم‌موجود یا ناموجود نیست." }, // NEW
  stockErrorTitle: "موجودی بارگذاری نشد", // NEW

  // ── recent orders ──
  ordersTitle: "آخرین سفارش‌ها",
  ordersAll: "همه سفارش‌ها",
  ordersAllMobile: "همه",
  colDate: "تاریخ",
  ordersEmptyTitle: "هنوز سفارشی ثبت نشده",
  ordersEmptyBody: "اولین فروش را ثبت کنید تا فهرست سفارش‌ها و سود هر کدام این‌جا نمایش داده شود.",
  ordersEmptyCta: "ثبت اولین فروش",
  ordersErrorTitle: "سفارش‌ها بارگذاری نشد", // NEW

  // ── pending settlements (NEW card: not in the design) ──
  settleTitle: "در انتظار تسویه", // NEW
  settleCaption: "وضعیت همین حالا؛ به بازه انتخابی بستگی ندارد", // NEW
  settleInactive: "غیرفعال", // NEW
  settleOverdue: (n: number) => `${fa(n)} سفارش معوق`, // NEW
  settleLink: "مشاهده تسویه‌ها", // NEW
  settleEmpty: "چیزی در انتظار تسویه نیست", // NEW
  settleErrorTitle: "تسویه‌ها بارگذاری نشد", // NEW

  // ── supplier debt (NEW card: not in the design) ──
  payTitle: "بدهی به تأمین‌کنندگان", // NEW
  payCaption: "وضعیت همین حالا؛ بدهی نقدی است و جزو سود و زیان نیست", // NEW
  payTotal: "مجموع بدهی", // NEW
  payInvoices: "فاکتورهای خرید تسویه‌نشده", // NEW
  payInvoiceCount: (n: number) => `${fa(n)} فاکتور`, // NEW
  payOldest: "قدیمی‌ترین خرید تسویه‌نشده", // NEW
  payTop: "بیشترین بدهی", // NEW
  payNoSupplier: "بدون تأمین‌کننده", // NEW
  payMore: (n: number) => `و ${fa(n)} تأمین‌کننده دیگر`, // NEW
  payLink: "مشاهده بدهی‌ها و پرداخت‌ها", // NEW
  payEmpty: "بدهی پرداخت‌نشده‌ای به تأمین‌کنندگان نیست", // NEW
  payErrorTitle: "بدهی تأمین‌کنندگان بارگذاری نشد", // NEW

  // ── first run ──
  welcomeTitle: `به مدیریت ${SHOP_NAME} خوش آمدید`,
  welcomeBody: "برای دیدن گزارش‌ها، ابتدا محصولات و کیت‌های بسته‌بندی را تعریف کنید و سپس اولین فروش را ثبت کنید.",
  welcomeCta: "تعریف محصولات",

  // Integrity check made after the app starts (api/integrity.py)
  integrityTitle: "بررسی داده‌ها ناهم‌خوانی پیدا کرد", // NEW
  integrityBody: "این بخش‌ها هنگام باز شدن برنامه با هم نخواندند. پشتیبان‌ها را نگه دارید و به سازندهٔ برنامه خبر دهید:", // NEW
  integrityIncomplete: "بررسی کامل نشد", // NEW
  integrityIncompleteBody: "بررسی خودکار داده‌ها پس از باز شدن برنامه تا آخر انجام نشد. با بستن و باز کردن برنامه دوباره انجام می‌شود.", // NEW
  integrityChecks: {
    a: "سلامت پایگاه داده", // NEW
    b: "تسویه‌ها", // NEW
    c: "سفارش‌ها", // NEW
    d1: "موجودی و گردش انبار", // NEW
    d2: "گردش انبارِ خریدها و تولید", // NEW
    d3: "گردش انبارِ سفارش‌ها", // NEW
    d4: "ضایعات خدمت", // NEW
    e: "بهای واحد", // NEW
    f: "شماره فاکتورها", // NEW
    g: "توزیع سود شرکا", // NEW
    h: "نام‌های تکراری", // NEW
    i: "سفارش‌های باطل و اصلاح‌شده", // NEW
    j: "بدهی به تأمین‌کنندگان", // NEW
    k: "خریدهای لغو یا اصلاح‌شده", // NEW
    l: "بهای کالای سفارش‌ها", // NEW
    m: "امانی", // NEW
    n: "سفارش‌های در انتظار متریال", // NEW
    o: "سود قابل برداشت", // NEW
    p: "پول شرکا", // NEW
    q: "وضعیت نقدینگی", // NEW
    r: "وام‌ها", // NEW
    s: "تخفیف‌ها", // NEW
    t: "سفارش‌های سازیتو", // NEW
  } as Record<string, string>,

  // ── shared states ──
  loadingAria: "در حال بارگذاری",
  errorCode: (code: string) => `کد خطا: ${code}`,
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.",
}
