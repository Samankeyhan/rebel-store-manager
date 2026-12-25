/**
 * Reports screen copy («گزارش‌ها»). // NEW file
 * Labels and state copy follow design/screens/12-reports.md §2. Every
 * explanation of a figure is written from docs/accounting-rules.md (§7, §8,
 * §9, §14) and the order statuses db/orders.py counts
 * (REVENUE_ELIGIBLE_STATUSES = PENDING, PAID, COMPLETED), not from the
 * design's tooltips, which predate those rules. Status names come from
 * components/common/status.tsx.
 */

import { ORDER_STATUSES } from "@/components/common/status"
import { currencyLabel, formatMoney, formatMoneyNumber } from "@/lib/money"
import { formatNumber } from "@/lib/persian-numbers"
import type { CashKey, PnlFigures, PnlKey } from "@/lib/reports"

const fa = formatNumber
const st = (s: keyof typeof ORDER_STATUSES) => `«${ORDER_STATUSES[s].name}»`
/** «در انتظار»، «پرداخت‌شده» و «تکمیل‌شده»: the revenue-eligible statuses. */
const ELIGIBLE = `${st("PENDING")}، ${st("PAID")} و ${st("COMPLETED")}`

export const R = {
  get unit() {
    return currencyLabel()
  },
  nil: "—", // NEW
  retry: "تلاش دوباره",
  loadingAria: "در حال بارگذاری",

  // ── shell ──
  tabsLabel: "نوع گزارش", // NEW
  tabPnl: "سود و زیان",
  tabProducts: "عملکرد محصولات",
  tabProductsShort: "محصولات",
  tabChannels: "کانال‌ها",
  tabCategories: "دسته‌ها", // NEW
  tabDiscounts: "تخفیف‌ها", // NEW

  // ── discounts (rules §7, §9) ──
  noReason: "بدون دلیل", // NEW
  colReason: "دلیل تخفیف", // NEW
  discLines: "تخفیف ردیف‌ها", // NEW
  discOrder: "تخفیف کل فاکتور", // NEW
  discountsByReason: "تخفیف‌ها به تفکیک دلیل", // NEW
  discountsEmptyTitle: "در این بازه تخفیفی داده نشده", // NEW
  discountsEmptyBody: "هیچ سفارشی در این بازه تخفیف ردیف یا تخفیف کل فاکتور ندارد.", // NEW
  consignmentCut: "کاهش قیمت فروش‌های امانی", // NEW
  consignmentCutHint: "فاصلهٔ قیمت خرده با قیمتی که با امانت‌دار توافق شده؛ تخفیف مشتری نیست و در جمع‌های بالا نمی‌آید.", // NEW
  discountsNote: `همان سفارش‌های سود و زیان (${ELIGIBLE}، بدون امانی و بدون سفارش‌های در انتظار متریال). سفارشی که هم تخفیف ردیف و هم تخفیف کل فاکتور با دو دلیل دارد، زیر هر دو دلیل شمرده می‌شود ولی در جمع یک سفارش است.`, // NEW
  checkDiscountLines: "جمع تخفیف ردیف‌ها = «تخفیف ردیف‌ها» در سود و زیان", // NEW
  checkDiscountOrders: "جمع تخفیف کل فاکتورها = «تخفیف کل فاکتور» در سود و زیان", // NEW
  checkDiscountMonths: "جمع ماه‌ها = جمع تخفیف‌ها", // NEW
  checkDiscountStatement: "فروش پیش از تخفیف − تخفیف‌ها = «فروش محصولات پس از تخفیف»", // NEW
  reasonsBothTitle: "هر دو نوع تخفیف با هم، به تفکیک دلیل", // NEW
  tabCash: "سود قابل تقسیم", // NEW
  tabCashShort: "قابل تقسیم", // NEW
  tabToCome: "پول در راه", // NEW
  tabToComeShort: "در راه", // NEW
  periodAria: "بازه گزارش", // NEW
  presetThisMonth: "این ماه",
  presetLastMonth: "ماه گذشته",
  presetThisYear: "امسال",
  presetLast30: "۳۰ روز اخیر", // NEW
  presetAll: "از ابتدا", // NEW
  presetCustom: "بازه دلخواه", // NEW
  allTime: "از ابتدا", // NEW
  monthPickerAria: "انتخاب یک ماه", // NEW
  monthPickerPlaceholder: "یک ماه…", // NEW
  rangeText: (from: string, to: string) => `${from} تا ${to}`,

  // ── states ──
  emptyTitle: "در این بازه داده‌ای وجود ندارد",
  emptyBody: "در بازه انتخاب‌شده سفارش، هزینه یا ضایعاتی ثبت نشده است. بازه دیگری انتخاب کنید.", // NEW (design: «تعدیلی»; adjustments never reach a report)
  emptyBodyMobile: "بازه دیگری انتخاب کنید.",
  errorTitle: "گزارش بارگذاری نشد",
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.",

  // ── «مطابقت» ──
  checkOk: (what: string) => `مطابقت: ${what}`, // NEW
  checkBad: (what: string) => `عدم مطابقت: ${what}`, // NEW
  checkBadDetail: (rows: string, pnl: string, diff: string) => `جمع ردیف‌ها ${rows} · سود و زیان ${pnl} · اختلاف ${diff}`, // NEW
  checkInvalid: (what: string) => `مطابقت بررسی نشد: ${what} (عدد نامعتبر از سرور)`, // NEW
  checkUnavailable: "مطابقت بررسی نشد: سود و زیان این بازه بارگذاری نشد.", // NEW
  checkStatement: (total: string) => `سطرهای بالای «${total}» با خود آن`, // NEW
  checkProductsRevenue: "جمع درآمد محصولات = «درآمد فروش اقلام» سود و زیان", // NEW
  checkProductsCost: "جمع بهای تمام‌شده محصولات = «بهای تمام‌شده کالای فروخته‌شده» سود و زیان", // NEW
  checkChannelsOrders: "جمع سفارش کانال‌ها = «تعداد سفارش» سود و زیان", // NEW
  checkChannelsRevenue: "جمع درآمد کانال‌ها = «جمع درآمد» سود و زیان", // NEW
  checkChannelsProfit: "جمع سود سفارش‌های کانال‌ها = «سود ناخالص» سود و زیان", // NEW
  checkPostageVariance: "پرداختی واقعی به پست − پست ثبت‌شده روی سفارش‌های ارسال‌شده = «مغایرت هزینه پست»", // NEW

  // ── P&L ──
  statementTitle: (period: string) => `صورت سود و زیان — ${period}`,
  statementCaption: (orders: number) => `${fa(orders)} سفارش · مبالغ به ${currencyLabel()}`,
  pctLegend: "درصد از جمع درآمد",
  groupRevenue: "درآمد", // NEW
  groupOrderCosts: "هزینه‌های سفارش‌ها", // NEW
  groupAfterGross: "پس از سود ناخالص", // NEW
  infoTitle: "اطلاعات تکمیلی (در جمع‌ها نمی‌آید)", // NEW
  explainAria: (label: string) => `توضیح «${label}»`,
  showAll: "نمایش همه توضیحات", // NEW
  hideAll: "بستن همه توضیحات", // NEW
  howTitle: "چطور حساب می‌شود", // NEW
  formulaTitle: "در این بازه", // NEW
  kpiNet: "سود خالص",
  kpiGross: "سود ناخالص",
  kpiNetCaption: (pct: string) => `${pct} از جمع درآمد`, // NEW
  kpiGrossCaption: "سود خود سفارش‌ها، پیش از مغایرت پست، زیان مرجوعی، ضایعات و هزینه‌های عملیاتی", // NEW
  ordersCount: (n: number) => `${fa(n)} سفارش`,
  /** Replaces the design's alert: pending orders do count (rules §9). */
  scopeNote:
    `سفارش‌های ${ELIGIBLE} با تاریخ سفارش در این بازه در درآمد و هزینه‌ها حساب می‌شوند؛ ` +
    `سفارش ${st("PENDING")} هم حساب می‌شود، حتی اگر پولش هنوز نرسیده باشد. ` +
    `سفارش‌های ${st("DRAFT")} در گزارش نمی‌آیند. سفارش‌های ${st("CANCELLED")} و ${st("REFUNDED")} در درآمد نمی‌آیند؛ ` +
    `هزینه‌ای که با آن‌ها از دست رفته در «زیان مرجوعی و لغو» آمده است. ` +
    `سفارش‌های ${st("VOIDED")} (فروشی که اشتباه ثبت شده) در هیچ عددی نمی‌آیند، حتی در زیان.`, // NEW
  // ── distributable profit (cash basis) ── // NEW block
  cashTitle: (period: string) => `سود قابل تقسیم — ${period}`,
  get cashCaption() {
    return `به روش نقدی: سود وقتی حساب می‌شود که پولش رسیده باشد · مبالغ به ${currencyLabel()}`
  },
  cashGroups: { money: "پول رسیده", fromMoney: "سود همراه آن پول", deductions: "پس از سود همراه دریافتی‌ها" },
  cashKpiPeriod: "سود قابل تقسیم دوره",
  cashKpiPeriodCaption: "سودی که پولش در این دوره رسیده است",
  cashKpiAvailable: "قابل تقسیم تا امروز (پس از برداشت‌ها)",
  cashKpiAvailableCaption: (cumulative: number, paid: number) =>
    `${formatMoney(cumulative)} سود نقدی از ابتدا، ${formatMoney(paid)} برداشت خالص`,
  bridgeTitle: "چرا با سود و زیان فرق دارد؟",
  bridgeAccrual: "سود خالص در سود و زیان",
  bridgeNotReceived: "فروش‌هایی که تا آخر دوره پولشان نرسیده",
  bridgeEarlier: "فروش‌های دوره‌های قبل که پولشان در این دوره رسید",
  bridgeDifference: "اختلاف تسویه‌ها",
  bridgeResult: "سود قابل تقسیم",
  bridgeSales: (n: number) => `${fa(n)} فروش`,
  returnedAfterSettlement: (n: number) =>
    `${fa(n)} سفارشِ تسویه‌شده بعداً مرجوع یا لغو شده است؛ پولش به مشتری برگشته و در دریافتی‌ها نیست.`,
  cashNote:
    "سود و زیان هر فروش را در روز ثبت سفارش حساب می‌کند و این برگه در روزی که پولش برسد. " +
    "سهم و ماندهٔ هر شریک (صفحهٔ «شرکا») از همین سود حساب می‌شود.",
  monthsTitle: "ماه به ماه",
  monthsNote: "قابل تقسیم = جمع از ابتدا منهای برداشت خالص (برداشت‌ها منهای واریزها) تا آخر آن ماه.",
  colMonth: "ماه",
  colDistributable: "سود قابل تقسیم",
  colCumulative: "جمع از ابتدا",
  colPaidOut: "برداشت خالص",
  colAvailable: "قابل تقسیم",
  colUndistributed: "تقسیم‌نشده در سود و زیان",
  monthRunning: "تا امروز",
  cashEmptyTitle: "هنوز فروش یا هزینه‌ای ثبت نشده است",
  cashEmptyBody: "با ثبت اولین فروش، سود قابل تقسیم اینجا نشان داده می‌شود.",
  checkBridge: "سود خالص − نرسیده‌ها + رسیده‌های قبلی + اختلاف تسویه = «سود قابل تقسیم»",
  checkBridgePnl: "سود خالصِ همین مقایسه = «سود خالص» سود و زیان",

  // ── money still to come ── // NEW block
  asOfLabel: "تا تاریخ",
  asOfToday: "امروز",
  asOfNote: "فروش‌هایی که تا این روز پولشان نرسیده است.",
  asOfPastNote:
    "برای روزهای گذشته، هر پولی که بعد از آن روز رسیده «در راه» حساب می‌شود. وضعیت و مبلغ سفارش‌ها همان است که امروز ثبت است: " +
    "سفارشی که بعداً لغو، مرجوع یا باطل شده اینجا نیست.",
  toComeCash: "پول در راه",
  toComeCashHint: "جمع سه بخش درگاه‌ها، پرداخت‌نشده‌ها و بدهی امانت‌دارها",
  toComeProfit: "سود همراه آن",
  toComeProfitHint: "این مقدار با رسیدن پول به «سود قابل تقسیم» اضافه می‌شود",
  toComeUnknown: (cash: number) => `سود ${formatMoney(cash)} از این پول هنوز معلوم نیست (سفارش ساخته نشده).`,
  cashLabel: "پول",
  profitLabel: "سود",
  profitUnknown: "نامعلوم",
  overdue: "دیرکرد",
  gatewayTitle: "تسویه‌نشده در درگاه‌ها",
  gatewayHint: "مشتری پرداخته، درگاه هنوز واریز نکرده. مبلغ = پرداخت مشتری منهای کارمزد.",
  gatewayEmpty: "پولی در درگاه‌ها نمانده است.",
  gatewayExpected: (date: string) => `واریز مورد انتظار: ${date}`,
  gatewayNoDate: "تاریخ واریز نامعلوم",
  gatewayMonthOf: (month: string) => `پرداخت‌های ${month}`,
  gatewayWaiting: (n: number) => `${fa(n)} سفارشِ در انتظار متریال`,
  gatewayDirect: (n: number, cash: number) =>
    `${fa(n)} سفارش کارت‌به‌کارت یا نقد (${formatMoney(cash)}) هنوز در تسویه‌ها ثبت نشده است. پولشان رسیده و اینجا حساب نمی‌شود؛ صفحه تسویه‌ها آن‌ها را هم نشان می‌دهد.`,
  unpaidTitle: "سفارش‌های پرداخت‌نشده",
  unpaidHint: "ثبت شده‌اند و مشتری هنوز پولشان را نداده است.",
  unpaidEmpty: "سفارش پرداخت‌نشده‌ای نیست.",
  unpaidOldest: (date: string) => `قدیمی‌ترین: ${date}`,
  consigneesTitle: "امانی‌ها",
  consigneesHint: "فروش‌هایی که امانت‌دار گزارش داده و هنوز پولش را نداده است.",
  consigneesEmpty: "بدهی امانی و کالای دست امانت‌دار وجود ندارد.",
  consigneesOwed: "بدهی امانت‌دارها",
  goodsOut: "کالای هنوز دست امانت‌دار",
  goodsOutHint: "هنوز فروخته نشده؛ پول در راه حساب نمی‌شود.",
  goodsUnits: (n: number) => `${fa(n)} عدد`,
  goodsAtCost: "به بهای تمام‌شده",
  goodsAtPrice: "به قیمت امانی",
  advancesTitle: "دریافتی برای سفارش‌های ساخته‌نشده",
  advancesHint: "پیش‌دریافت است: پولش رسیده ولی تا سفارش ساخته و ارسال نشود سود نیست. در جمع بالا نمی‌آید.",
  advancesEmpty: "پیش‌دریافتی وجود ندارد.",
  timelineTitle: "کی می‌رسد",
  timelineHint: "ماه واریز مورد انتظار. دیرکردها در همین ماه آمده‌اند؛ پرداخت‌نشده‌ها و امانی‌ها تاریخ ندارند.",
  noDate: "بدون تاریخ",
  timelineOverdue: (cash: number) => `${formatMoney(cash)} دیرکرد`,
  reconcileTitle: "تطبیق با سود و زیان",
  reconcileHint: "سودِ همه فروش‌ها از ابتدا تا این روز، یا رسیده یا در راه است.",
  reconcileDistributable: "سود قابل تقسیم از ابتدا",
  reconcileDistributableHint: "سودی که پولش رسیده، پس از هزینه‌ها",
  reconcileToCome: "سود همراه پول در راه",
  reconcileToComeHint: "سه بخش بالا",
  reconcileDifferences: "اختلاف تسویه‌ها",
  reconcileDifferencesHint: "درگاه‌ها بیشتر (یا کمتر) از انتظار واریز کرده‌اند؛ در سود و زیان نیست",
  reconcileAccrual: "سود خالص در سود و زیان",
  reconcileAccrualHint: "از ابتدا تا این روز",
  reconcileAdvances: "پیش‌دریافت (در هیچ‌کدام از دو سود نیست)",
  checkToCome: "پول در راه = درگاه‌ها + پرداخت‌نشده‌ها + امانی‌ها",
  checkToComeProfit: "سود همراه = درگاه‌ها + پرداخت‌نشده‌ها + امانی‌ها",
  checkTimelineCash: "جمع ماه‌ها = پول در راه",
  checkTimelineProfit: "جمع سود ماه‌ها = سود همراه",
  checkReconciliation: "قابل تقسیم + سود در راه − اختلاف تسویه‌ها = «سود خالص» سود و زیان",

  // ── comparison with the previous period ──
  compareToggle: "مقایسه با دوره قبل", // NEW
  colThisPeriod: "این دوره", // NEW
  colPreviousPeriod: "دوره قبل", // NEW
  colChange: "تغییر", // NEW
  colChangePct: "٪ تغییر", // NEW
  colRevenueShare: "٪ درآمد", // NEW
  compareCaption: (previous: string) => `دوره قبل: ${previous}`, // NEW
  comparePartial: (current: string, previous: string) =>
    `این دوره هنوز تمام نشده: ${current} با همین تعداد روز از دوره قبل (${previous}) مقایسه می‌شود.`, // NEW (rules §9)
  compareUnavailable: "برای این بازه دوره قبلی برای مقایسه وجود ندارد.", // NEW
  compareNote: "تغییر = این دوره − دوره قبل. سبز یعنی به سود کمک کرده و قرمز یعنی از آن کم کرده است.", // NEW
  expenseCategoriesTitle: "به تفکیک دسته", // NEW
  checkPrevExpenses: "جمع دسته‌های دوره قبل = «هزینه‌های عملیاتی» دوره قبل", // NEW
  signAdd: "به سود اضافه می‌شود", // NEW (screen-reader text for «+»)
  signSub: "از سود کم می‌شود", // NEW (screen-reader text for «−»)

  // ── products ──
  searchLabel: "جستجوی محصول", // NEW
  searchPlaceholder: "نام محصول…", // NEW
  colProduct: "محصول",
  colUnits: "تعداد فروش",
  get colRevenue() {
    return `درآمد (${currencyLabel()})`
  },
  get colCost() {
    return `بهای تمام‌شده (${currencyLabel()})`
  },
  // NEW: display only, next to the frozen cost; never part of a total.
  colCurrentCost: "بهای فعلی هر واحد (برآورد)",
  get colProfit() {
    return `سود (${currencyLabel()})`
  },
  colMargin: "حاشیه سود",
  sortBy: "مرتب‌سازی", // NEW
  sortAsc: "صعودی", // NEW
  sortDesc: "نزولی", // NEW
  sortLabels: {
    name: "نام", // NEW
    units: "تعداد فروش",
    revenue: "درآمد", // NEW
    cost: "بهای تمام‌شده", // NEW
    profit: "سود", // NEW
    margin: "حاشیه سود",
  },
  total: "جمع",
  totalFiltered: (n: number) => `جمع ${fa(n)} نتیجه`, // NEW
  productsNote:
    "سود محصول = درآمد اقلام پس از تخفیف − بهای تمام‌شده. هزینه ارسال، بسته‌بندی، پست و کارمزد در سطح سفارش است و در «سود و زیان» می‌آید.", // NEW (design text plus fees)
  productsEmptyTitle: "در این بازه محصولی فروخته نشده", // NEW
  productsEmptyBody: "سفارش‌های این بازه هیچ قلم محصولی ندارند، یا فقط هزینه و ضایعات ثبت شده است.", // NEW
  searchEmpty: (q: string) => `محصولی با «${q}» پیدا نشد`, // NEW
  clearSearch: "پاک کردن جستجو", // NEW
  productsAria: "عملکرد محصولات", // NEW

  // ── channels ──
  chartRevenue: "درآمد به تفکیک کانال",
  chartProfit: "سود سفارش‌ها به تفکیک کانال",
  get chartCaption() {
    return currencyLabel()
  },
  chartRevenueAria: "نمودار میله‌ای درآمد کانال‌ها",
  chartProfitAria: "نمودار میله‌ای سود کانال‌ها",
  colChannel: "کانال",
  colOrders: "سفارش",
  get colOrderProfit() {
    return `سود سفارش‌ها (${currencyLabel()})`
  },
  channelsNote:
    "سود سفارش = درآمد سفارش − بهای تمام‌شده − بسته‌بندی − پست (تخمینی) − کارمزد. مغایرت پست، زیان مرجوعی، ضایعات و هزینه‌های عملیاتی به کانال نسبت داده نمی‌شوند. کانالی که در این بازه سفارش نداشته، نمایش داده نمی‌شود.", // NEW (rules §7)
  channelsEmptyTitle: "در این بازه سفارشی ثبت نشده", // NEW
  channelsEmptyBody: "فقط سفارش‌های در انتظار، پرداخت‌شده و تکمیل‌شده به کانال‌ها می‌آیند.", // NEW
  channelsAria: "کانال‌ها", // NEW
  colAvgOrder: "میانگین سفارش", // NEW
  avgOrderNote: "میانگین سفارش = جمع درآمد کانال ÷ تعداد سفارش آن، گردشده.", // NEW (rules §9)

  // ── categories ──
  categoriesAria: "فروش به تفکیک دسته", // NEW
  colCategoryName: "دسته / محصول", // NEW
  colConsignment: "از این: امانی", // NEW
  consignmentUnits: (n: number) => `${fa(n)} عدد`, // NEW
  sortCategoriesBy: "مرتب‌سازی بر اساس", // NEW
  expandRow: (name: string) => `باز کردن «${name}»`, // NEW
  collapseRow: (name: string) => `بستن «${name}»`, // NEW
  inactiveCategory: "غیرفعال", // NEW
  categoriesEmptyTitle: "در این بازه محصولی فروخته نشده", // NEW
  categoriesEmptyBody: "فقط فروش محصولات (و فروش امانی) در دسته‌ها می‌آید.", // NEW
  categoriesNotes: [
    "تعداد و درآمد: اقلام سفارش‌های این بازه پس از تخفیف هر ردیف، بدون هزینه ارسال؛ فروش امانی هم حساب شده است.", // NEW
    "بهای تمام‌شده: بهای واحدی که هنگام فروش روی سفارش ثبت شده × تعداد. سود = درآمد − بهای تمام‌شده؛ حاشیه سود = سود ÷ درآمد.", // NEW
    "«از این: امانی»: سهم فروش امانی از همان تعداد و درآمد؛ جدا به آن‌ها اضافه نمی‌شود.", // NEW
    "هر محصول در دسته‌ای که امروز دارد می‌آید؛ اگر دسته‌اش را عوض کنید، فروش‌های گذشته‌اش هم به دسته جدید می‌روند.", // NEW
    "بسته‌بندی، پست، کارمزد و هزینه ارسال در سطح سفارش است و به دسته‌ها نسبت داده نمی‌شود.", // NEW
  ],
  checkCategoriesRevenue: "جمع درآمد دسته‌ها = «درآمد فروش اقلام» سود و زیان", // NEW
  checkCategoriesCost: "جمع بهای تمام‌شده دسته‌ها = «بهای تمام‌شده کالای فروخته‌شده» سود و زیان", // NEW
  checkCategoriesConsignment: "جمع امانی دسته‌ها = «فروش امانی» سود و زیان", // NEW

  // ── part 2: shell ──
  tabShipping: "ارسال و پست", // NEW
  tabShippingShort: "ارسال", // NEW
  tabPayments: "روش‌های پرداخت", // NEW
  tabPaymentsShort: "پرداخت", // NEW
  tabWaste: "ضایعات", // NEW
  tabExpenses: "هزینه‌ها و خرید", // NEW
  tabExpensesShort: "هزینه‌ها", // NEW
  partLoadFailed: "این بخش بارگذاری نشد.", // NEW
  perOrder: "هر سفارش ارسالی", // NEW
  openList: "مشاهده فهرست", // NEW
  openListOf: (what: string) => `مشاهده فهرست «${what}»`, // NEW

  // ── shipping ──
  shippingTitle: "اقتصاد ارسال", // NEW
  shippingCaption: (shipped: number, all: number) => `${fa(shipped)} سفارش ارسالی از ${fa(all)} سفارش این بازه`, // NEW
  shippingScope:
    `سفارش ارسالی = سفارش‌های ${ELIGIBLE} این بازه در کانال‌هایی که پست دارند (تنظیمات کانال). ` +
    "همه ارقام این گزارش فقط همین سفارش‌ها را می‌شمارند، پس ممکن است با درآمد هزینه ارسال، بسته‌بندی و پست تخمینی در «سود و زیان» (همه سفارش‌ها) فرق داشته باشند.", // NEW (rules §9)
  shippingByChannel: "ارسال به تفکیک کانال", // NEW
  colShipped: "سفارش ارسالی", // NEW
  get colShippingRevenue() {
    return `درآمد ارسال (${currencyLabel()})`
  }, // NEW
  get colPackaging() {
    return `بسته‌بندی (${currencyLabel()})`
  }, // NEW
  get colPostageEstimated() {
    return `پست تخمینی (${currencyLabel()})`
  }, // NEW
  get colShipNet() {
    return `نتیجه ارسال (${currencyLabel()})`
  }, // NEW
  get colShipNetPerOrder() {
    return `نتیجه هر سفارش (${currencyLabel()})`
  }, // NEW
  shippingChannelNote: "نتیجه ارسال هر کانال با پست تخمینی است؛ جمع آن‌ها همان «نتیجه ارسال (با پست تخمینی)» بالاست.", // NEW
  shippingEmptyTitle: "در این بازه سفارش ارسالی یا پرداختی به پست نبوده", // NEW
  shippingEmptyBody: "فقط سفارش‌های کانال‌هایی که پست دارند در این گزارش می‌آیند.", // NEW
  shippingNoChannels: "در این بازه سفارش ارسالی ثبت نشده؛ فقط پرداخت به پست بوده است.", // NEW
  checkShipShipped: "جمع سفارش ارسالی کانال‌ها = سفارش ارسالی خلاصه", // NEW
  checkShipRevenue: "جمع درآمد ارسال کانال‌ها = درآمد هزینه ارسال خلاصه", // NEW
  checkShipPackaging: "جمع بسته‌بندی کانال‌ها = بسته‌بندی خلاصه", // NEW
  checkShipEstimated: "جمع پست تخمینی کانال‌ها = پست تخمینی خلاصه", // NEW
  checkShipNet: "جمع نتیجه کانال‌ها = نتیجه ارسال (با پست تخمینی)", // NEW
  checkShipActualResult: "درآمد ارسال − بسته‌بندی − پرداختی واقعی = نتیجه ارسال (با پرداختی واقعی)", // NEW
  checkShipGap: "پست تخمینی − پرداختی واقعی = اختلاف پست", // NEW
  checkShipOrders: "تعداد سفارش این بازه = «تعداد سفارش» سود و زیان", // NEW
  checkShipPostageActual: "پرداختی واقعی به پست = «پرداختی واقعی به پست» سود و زیان", // NEW

  // ── payment methods ──
  paymentsOrdersTitle: "سفارش‌ها و کارمزد", // NEW
  paymentsSettleTitle: "تسویه", // NEW
  colMethod: "روش پرداخت", // NEW
  colRule: "قاعده تسویه", // NEW
  get colCustomerTotal() {
    return `مبلغ مشتری (${currencyLabel()})`
  }, // NEW
  get colFees() {
    return `کارمزد (${currencyLabel()})`
  }, // NEW
  get colFeesLost() {
    return `کارمزد از دست‌رفته (${currencyLabel()})`
  }, // NEW
  get colPending() {
    return `در انتظار تسویه (${currencyLabel()})`
  }, // NEW
  get colSettledExpected() {
    return `تسویه‌شده: مورد انتظار (${currencyLabel()})`
  }, // NEW
  get colSettledReceived() {
    return `تسویه‌شده: دریافتی (${currencyLabel()})`
  }, // NEW
  get colSettleDiff() {
    return `اختلاف (${currencyLabel()})`
  }, // NEW
  feesLostShort: "کارمزد از دست‌رفته", // NEW
  pendingShort: "در انتظار تسویه", // NEW
  settledExpectedShort: "مورد انتظار", // NEW
  settledReceivedShort: "دریافتی", // NEW
  customerTotalShort: "مبلغ مشتری", // NEW
  feesShort: "کارمزد", // NEW
  settleDiffShort: "اختلاف", // NEW (settlements' word)
  openSettlements: (name: string) => `تاریخچه تسویه‌های «${name}»`, // NEW
  paymentsEmptyTitle: "در این بازه پرداخت یا تسویه‌ای ثبت نشده", // NEW
  paymentsEmptyBody: "سفارش، کارمزد و تسویه‌ای برای هیچ روش پرداختی در این بازه نیست.", // NEW
  checkPayOrders: "جمع سفارش روش‌ها = «تعداد سفارش» سود و زیان", // NEW
  checkPayRevenue: "جمع مبلغ مشتری روش‌ها = «جمع درآمد» سود و زیان", // NEW
  checkPayFees: "جمع کارمزد روش‌ها = «کارمزد تراکنش» سود و زیان", // NEW
  checkPayLostFees: "جمع کارمزد از دست‌رفته روش‌ها = «کارمزد از دست‌رفته در مرجوعی و لغو» سود و زیان", // NEW

  // ── waste ──
  wasteAria: "ضایعات", // NEW
  colItem: "کالا", // NEW
  colQuantity: "مقدار", // NEW
  colEvents: "دفعات ثبت", // NEW
  get colWasteCost() {
    return `بها (${currencyLabel()})`
  }, // NEW
  kindProduct: "محصول", // NEW
  kindMaterial: "متریال", // NEW
  unknownCost: "نامعلوم", // NEW
  unknownCostTitle: "بهای واحد هیچ‌کدام از ثبت‌های این قلم معلوم نبود؛ در جمع ضایعات حساب نشده.", // NEW (rules §8)
  partialCost: (n: number) => `${fa(n)} ثبت بی‌بها؛ در این مبلغ حساب نشده`, // NEW (rules §8)
  unknownRows: (n: number) => `${fa(n)} قلم با بهای نامعلوم`, // NEW
  openAdjustments: (name: string) => `ضایعات «${name}» در «تعدیل موجودی»`, // NEW
  wasteEmptyTitle: "در این بازه ضایعاتی ثبت نشده", // NEW
  wasteEmptyBody: "ضایعات از «تعدیل موجودی» ثبت می‌شود.", // NEW
  checkWaste: "جمع بهای معلوم اقلام = «ضایعات» سود و زیان", // NEW

  // ── expenses & purchases ──
  expensesTitle: "هزینه‌های عملیاتی به تفکیک دسته", // NEW
  colCategory: "دسته", // NEW
  colCount: "تعداد", // NEW
  get colAmount() {
    return `مبلغ (${currencyLabel()})`
  }, // NEW
  colShare: "سهم", // NEW
  openExpenses: (name: string) => `هزینه‌های دسته «${name}»`, // NEW
  expensesEmptyTitle: "در این بازه هزینه‌ای ثبت نشده", // NEW
  expensesEmptyBody: "هزینه‌ها از صفحه «هزینه‌ها» ثبت می‌شوند.", // NEW
  checkExpenses: "جمع دسته‌ها = «هزینه‌های عملیاتی» سود و زیان", // NEW
  purchasesTitle: "خرید موجودی و خدمت (جزو هزینه‌ها نیست)", // NEW
  purchasesMaterial: "خرید متریال", // NEW
  purchasesService: "خرید خدمت", // NEW
  purchasesProduct: "خرید محصول", // NEW
  purchasesCount: (n: number) => `${fa(n)} قلم`, // NEW (lines of purchase invoices)
  purchasesInvoices: (n: number) => `${fa(n)} فاکتور خرید در این بازه`, // NEW
  purchasesNote:
    "جمع مبلغ اقلام فاکتورهای خریدی که تاریخ خریدشان در این بازه است. خرید، موجودی است نه هزینه: موجودی و میانگین موزون بهای آن را بالا می‌برد و فقط وقتی فروخته یا مصرف شود، به‌صورت بهای تمام‌شده (یا بهای ساخت و بسته‌بندی) به سود و زیان می‌رسد. خرید خدمت موجودی ندارد و فقط وقتی در تولید یا بسته‌بندی مصرف شود یا ضایع شود به سود و زیان می‌رسد. هیچ رقمی از سود و زیان شامل خرید نیست؛ این جمع‌ها جدا گزارش می‌شوند و با هزینه‌های عملیاتی جمع نمی‌شوند.", // NEW (rules §9, §2, §22)
  openPurchases: (what: string) => `فهرست «${what}»`, // NEW
}

// ── part 2 explanations (docs/accounting-rules.md) ─────────────────────────

/** Shipping summary figures (rules §9 «Shipping summary»). */
export const SHIPPING_EXPLAIN = {
  shipping_revenue: {
    label: "درآمد هزینه ارسال",
    meaning: "هزینه ارسالی که از مشتری‌های سفارش‌های ارسالی گرفته شده.", // NEW
    how: "جمع هزینه ارسال سفارش‌های ارسالی.", // NEW
  },
  packaging_cost: {
    label: "بسته‌بندی",
    meaning: "بهای کیت بسته‌بندی سفارش‌های ارسالی.", // NEW
    how: "سفارش کانالی که پست ندارد (مثل حضوری) و کیت داشته، هزینه همان فروش است نه ارسال، و اینجا نمی‌آید.", // NEW
  },
  postage_estimated: {
    label: "هزینه پست (تخمینی)",
    meaning: "جمع هزینه پستی که هنگام ثبت روی هر سفارش ارسالی گذاشته شد.", // NEW
    how: "جمع پست ثبت‌شده روی سفارش‌های ارسالی.", // NEW
  },
  net_shipping_result_estimated: {
    label: "نتیجه ارسال (با پست تخمینی)", // NEW
    meaning: "عدد اصلی این گزارش: درآمد هزینه ارسال − بسته‌بندی − پست تخمینی.", // NEW
    how: "هر سفارش ارسالی با پستی که رویش ثبت شده حساب می‌شود، پس بازه‌ای که پرداخت‌هایش به پست هنوز ثبت نشده، سودده به نظر نمی‌رسد.", // NEW
  },
  postage_actual: {
    label: "پرداختی واقعی به پست", // NEW
    meaning: "جمع پرداخت‌های ثبت‌شده به اداره پست که تاریخ پرداختشان در این بازه است.", // NEW
    how: "فیلتر کانال ندارد: پرداخت به پست برای بسته‌هاست و فقط سفارش‌های ارسالی بسته دارند.", // NEW
  },
  net_shipping_result: {
    label: "نتیجه ارسال (با پرداختی واقعی)", // NEW
    meaning: "درآمد هزینه ارسال − بسته‌بندی − پرداختی واقعی به پست.", // NEW
    how: "پرداخت‌های به پست ممکن است در بازه دیگری از سفارش‌ها ثبت شوند؛ عدد اصلی، نتیجه با پست تخمینی است.", // NEW
  },
  postage_gap: {
    label: "اختلاف پست (تخمین − پرداخت)", // NEW
    meaning: "هزینه پست (تخمینی) − پرداختی واقعی به پست.", // NEW
    how: `مثبت یعنی بخشی از پست تخمینی این بازه هنوز پرداخت یا ثبت نشده است. این همان «مغایرت هزینه پست» سود و زیان نیست؛ آن یکی پست سفارش‌های ${st("REFUNDED")} را هم حساب می‌کند.`, // NEW
  },
  averages: {
    label: "میانگین هر سفارش ارسالی", // NEW
    meaning: "هر جمع ÷ تعداد سفارش ارسالی، گردشده؛ بدون سفارش ارسالی صفر.", // NEW
    how: "",
  },
} as const

/** Payment-method report columns (rules §14 «Payment-method report»). */
export const PAYMENTS_EXPLAIN = {
  orders: `سفارش، مبلغ مشتری و کارمزد: سفارش‌های ${ELIGIBLE} با تاریخ سفارش در این بازه. مبلغ مشتری = اقلام پس از تخفیف + هزینه ارسال. جمع این ستون‌ها با «تعداد سفارش»، «جمع درآمد» و «کارمزد تراکنش» سود و زیان برابر است.`, // NEW
  feesLost: `کارمزد از دست‌رفته: کارمزد سفارش‌های ${st("REFUNDED")} و سفارش‌های ${st("CANCELLED")} که کالایشان کسر شده بود، با تاریخ سفارش در این بازه. جمع آن بخش کارمزد «زیان مرجوعی و لغو» است؛ «زیان مرجوعی و لغو» بسته‌بندی و پست سفارش‌های ${st("REFUNDED")} را هم دارد.`, // NEW
  pending: "در انتظار تسویه: جمع (مبلغ مشتری − کارمزد) سفارش‌هایی که الان منتظر تسویه‌اند (روش پرداخت دارند، پرداخت‌شده یا تکمیل‌شده و هنوز تسویه نشده)، با تاریخ سفارش در این بازه. ممکن است منفی باشد.", // NEW
  settled: "تسویه‌شده: تسویه‌هایی که تاریخ تسویه‌شان در این بازه است؛ مبلغ مورد انتظار (هنگام ثبت تسویه ثبت شده) و مبلغ دریافتی. اختلاف = دریافتی − مورد انتظار. ردیف «بدون روش پرداخت» تسویه ندارد.", // NEW
} as const

/** Waste report (rules §8). */
export const WASTE_EXPLAIN =
  "بهای هر قلم = جمع (مقدار × بهای واحد در لحظه ثبت ضایعات)، دقیق حساب و یک بار گرد می‌شود؛ «ضایعات» سود و زیان جمع همین مبلغ‌هاست. ثبتی که بهای واحدش معلوم نبود در مقدار و دفعات می‌آید ولی در بها نه؛ اگر هیچ ثبتی از یک قلم بها نداشته باشد، بهای آن نامعلوم است. «تعدیل موجودی» (اصلاح شمارش) در سود و زیان نمی‌آید." // NEW

// ── P&L key explanations ───────────────────────────────────────────────────

type Explain = {
  label: string
  /** Mobile label where design 12 shortens it. */
  short?: string
  /** What the figure means, in plain Persian. */
  meaning: string
  /** How db/ computes it (accounting-rules). */
  how: string
  /** The sum with this period's figures, when every operand is a returned key. */
  formula?: (p: PnlFigures) => string
}

const n = (rial: number) => formatMoneyNumber(rial)
/** «a − b + c = r تومان», each term signed by its real value. */
function sum(first: number, terms: [sign: 1 | -1, value: number][], result: number): string {
  let s = n(first)
  for (const [sign, v] of terms) {
    const signed = sign * v
    s += signed < 0 ? ` − ${n(Math.abs(v))}` : ` + ${n(Math.abs(v))}`
  }
  return `${s} = ${formatMoney(result)}`
}

const DAYS = "بازه روزهای کامل به وقت فروشگاه است و هر دو سر آن حساب می‌شود."

export const PNL_EXPLAIN: Record<PnlKey, Explain> = {
  product_sales_gross: {
    label: "فروش محصولات پیش از تخفیف", // NEW
    meaning: "مبلغ اقلام فروخته‌شده به قیمت روی فاکتور، پیش از هر تخفیفی و بدون فروش امانی.", // NEW
    how: `برای هر ردیف سفارش: تعداد × قیمت واحد، روی سفارش‌های ${ELIGIBLE} همه کانال‌ها به‌جز امانی. ${DAYS}`, // NEW (rules §9)
  },
  customer_line_discounts: {
    label: "تخفیف ردیف‌ها", // NEW
    meaning: "تخفیف‌هایی که روی یک ردیف سفارش داده شده؛ بالا به تفکیک دلیل آمده است.", // NEW
    how: "جمع تخفیف ردیف‌های همان سفارش‌ها. کاهش قیمت فروش‌های امانی اینجا نیست.", // NEW (rules §9)
  },
  customer_order_discounts: {
    label: "تخفیف کل فاکتور", // NEW
    meaning: "تخفیف‌هایی که روی کل یک فاکتور داده شده؛ بالا به تفکیک دلیل آمده است.", // NEW
    how: "جمع تخفیف کل فاکتور همان سفارش‌ها. از جمع اقلام پس از تخفیف ردیف کم می‌شود، نه از هزینه ارسال، و به نسبت مبلغ بین ردیف‌ها پخش می‌شود تا سود هر محصول درست بماند.", // NEW (rules §7)
  },
  product_sales_revenue: {
    label: "فروش محصولات پس از تخفیف", // NEW
    meaning: "مبلغ اقلام فروخته‌شده پس از تخفیف ردیف و تخفیف کل فاکتور، بدون فروش امانی و بدون هزینه ارسال.", // NEW
    formula: (p) =>
      sum(
        p.product_sales_gross,
        [
          [-1, p.customer_line_discounts],
          [-1, p.customer_order_discounts],
        ],
        p.product_sales_revenue
      ),
    how: `برای هر ردیف سفارش: تعداد × قیمت واحد − تخفیف ردیف − سهم ردیف از تخفیف کل فاکتور، روی سفارش‌های ${ELIGIBLE} همه کانال‌ها به‌جز امانی که تاریخ سفارششان در این بازه است. سفارشی که منتظر متریال است تا وقتی «ساخت و ارسال» نشود نمی‌آید. ${DAYS}`, // NEW (rules §9, §25)
  },
  consignment_revenue: {
    label: "فروش امانی", // NEW
    meaning: "کالاهایی که امانت‌دارها اعلام کرده‌اند فروخته‌اند، به قیمتی که هنگام تحویل ثبت شد.", // NEW (rules §24)
    how: "تعداد فروخته‌شده × قیمت امانت‌دار، در روز فروش. تا وقتی امانت‌دار فروش را اعلام نکرده، کالای تحویلی درآمد نیست. این درآمد است، نه پول دریافت‌شده: امانت‌دار ممکن است بعداً پرداخت کند.", // NEW (rules §24)
  },
  consignment_cogs: {
    label: "بهای تمام‌شده فروش امانی", // NEW
    meaning: "بخشی از «بهای تمام‌شده کالای فروخته‌شده» که مربوط به فروش امانی است.", // NEW
    how: "تعداد فروخته‌شده × بهای واحدی که هنگام تحویل امانی ثبت شد. فقط برای توضیح آمده و دوباره از سود کم نمی‌شود.", // NEW
  },
  items_revenue: {
    label: "درآمد فروش اقلام",
    meaning: "مبلغ اقلام فروخته‌شده پس از کسر تخفیف‌ها، بدون هزینه ارسال.", // NEW
    how: `برای هر ردیف سفارش: تعداد × قیمت واحد − تخفیف ردیف − سهم ردیف از تخفیف کل فاکتور. جمع روی سفارش‌های ${ELIGIBLE} که تاریخ سفارششان در این بازه است. ${st("PENDING")} هم حساب می‌شود، حتی اگر پولش هنوز نرسیده باشد. پیش‌نویس، ${st("CANCELLED")}، ${st("REFUNDED")} و ${st("VOIDED")} حساب نمی‌شوند. ${DAYS}`, // NEW
  },
  shipping_revenue: {
    label: "درآمد هزینه ارسال",
    meaning: "هزینه ارسالی که از مشتری‌ها گرفته شده است.", // NEW
    how: `جمع هزینه ارسال همان سفارش‌ها (${ELIGIBLE}). پیش‌فرض آن از تنظیمات کانال می‌آید (فقط کانال‌هایی که هزینه ارسال می‌گیرند) و روی هر سفارش قابل تغییر است.`, // NEW
  },
  total_revenue: {
    label: "جمع درآمد",
    meaning: "کل مبلغی که مشتری‌ها بابت سفارش‌های این بازه پرداخت می‌کنند؛ همان مبلغ فاکتور مشتری.", // NEW
    how: "فروش محصولات پس از تخفیف + فروش امانی + درآمد هزینه ارسال. «٪ درآمد» هر سطر نسبت به همین عدد است.", // NEW
    formula: (p) =>
      sum(
        p.product_sales_revenue,
        [
          [1, p.consignment_revenue],
          [1, p.shipping_revenue],
        ],
        p.total_revenue
      ),
  },
  cogs: {
    label: "بهای تمام‌شده کالای فروخته‌شده",
    short: "بهای تمام‌شده کالا",
    meaning: "بهای ساخت یا خرید همان کالاهایی که در این سفارش‌ها فروخته شده.", // NEW
    how: "برای هر ردیف: تعداد × بهای تمام‌شده واحد در لحظه ثبت سفارش (میانگین موزون موجودی). برای محصول «ساخت هنگام فروش»، واحدهایی که ساخته می‌شوند به بهای دستور ساخت در همان لحظه حساب می‌شوند. این عدد روی سفارش ثبت می‌شود و با تغییر بعدی بهای کالا عوض نمی‌شود.", // NEW
  },
  packaging_cost: {
    label: "بسته‌بندی",
    meaning: "بهای کیت بسته‌بندی سفارش‌ها.", // NEW
    how: "کیت سفارش: کیتی که روی سفارش انتخاب شده، وگرنه کیت پیش‌فرض کانال، وگرنه هیچ. بهای کیت = جمع (مقدار × بهای متریال) در لحظه ثبت سفارش؛ روی سفارش ثبت می‌شود و دیگر تغییر نمی‌کند.", // NEW
  },
  postage_estimated: {
    label: "هزینه پست (تخمینی)",
    meaning: "تخمین هزینه پستی که هنگام ثبت روی هر سفارش گذاشته شد.", // NEW
    how: "در لحظه ثبت سفارش: مبلغی که دستی وارد شده؛ وگرنه اگر کانال پست دارد، تخمین فعلی پست (جمع پرداختی ÷ جمع تعداد سفارش در چند پرداخت اخیر به پست؛ تعداد در تنظیمات؛ بدون هیچ پرداخت ثبت‌شده، تخمین پیش‌فرض تنظیمات)؛ وگرنه صفر. روی سفارش ثبت می‌شود و دیگر تغییر نمی‌کند.", // NEW
  },
  transaction_fees: {
    label: "کارمزد تراکنش",
    meaning: "کارمزدی که روش پرداخت (درگاه، کارت‌خوان…) از مبلغ سفارش برمی‌دارد.", // NEW
    how: "هنگام ثبت سفارش از روی روش پرداخت حساب می‌شود: درصد کارمزد × جمع مبلغ سفارش (با سقف، اگر روش سقف داشته باشد) + مبلغ ثابت هر تراکنش؛ یا دستی وارد می‌شود. روی سفارش ثبت می‌شود و تغییر بعدی کارمزد روش پرداخت، سفارش‌های قبلی را عوض نمی‌کند. سفارش بدون روش پرداخت کارمزد ندارد.", // NEW
  },
  gross_profit: {
    label: "سود ناخالص",
    meaning: "سود خود سفارش‌ها: درآمد منهای هزینه‌هایی که مستقیم روی سفارش ثبت شده.", // NEW
    how: "جمع درآمد − بهای تمام‌شده − بسته‌بندی − پست (تخمینی) − کارمزد.", // NEW
    formula: (p) =>
      sum(
        p.total_revenue,
        [
          [-1, p.cogs],
          [-1, p.packaging_cost],
          [-1, p.postage_estimated],
          [-1, p.transaction_fees],
        ],
        p.gross_profit
      ),
  },
  postage_variance: {
    label: "مغایرت هزینه پست",
    meaning: "فرق پولی که واقعاً به پست پرداخت شد با تخمین‌هایی که روی سفارش‌ها ثبت شده بود.", // NEW
    how: `پرداختی واقعی به پست در این بازه − «پست ثبت‌شده روی سفارش‌های ارسال‌شده» (سفارش‌های ${ELIGIBLE} و ${st("REFUNDED")} همین بازه). مثبت یعنی پست بیش از تخمین هزینه داشته و از سود کم می‌شود (−)؛ منفی یعنی کمتر از تخمین بوده و به سود برمی‌گردد (+).`, // NEW
    formula: (p) => sum(p.postage_actual, [[-1, p.postage_committed]], p.postage_variance), // NEW
  },
  refund_losses: {
    label: "زیان مرجوعی و لغو",
    meaning: "هزینه‌هایی که با مرجوعی یا لغو سفارش‌ها از دست رفت. درآمد این سفارش‌ها در درآمد نمی‌آید.", // NEW
    how: `برای سفارش‌های ${st("REFUNDED")} این بازه: بسته‌بندی + پست + کارمزد. برای سفارش‌های ${st("CANCELLED")} که کالایشان کسر شده بود: فقط کارمزد (چیزی ارسال نشده، پس بسته‌بندی و پست زیان نیست). بخش کارمزد آن جداگانه در «کارمزد از دست‌رفته در مرجوعی و لغو» آمده است.`, // NEW
  },
  waste_cost: {
    label: "ضایعات",
    meaning: "ارزش کالا و متریالی که به‌عنوان ضایعات ثبت شده.", // NEW
    how: "برای هر کالا: جمع (مقدار × بهای واحد در لحظه ثبت ضایعات)، که یک بار گرد می‌شود؛ این ردیف جمع همین مبلغ‌هاست. ضایعاتی که بهای واحدش معلوم نبود حساب نمی‌شود. «تعدیل موجودی» (اصلاح شمارش) در سود و زیان نمی‌آید.", // NEW
  },
  operating_expenses: {
    label: "هزینه‌های عملیاتی",
    meaning: "هزینه‌های جاری فروشگاه که در «هزینه‌ها» ثبت شده و به سفارش خاصی مربوط نیست.", // NEW
    how: "جمع هزینه‌هایی که تاریخشان در این بازه است. خرید متریال و محصول جزو آن نیست: خرید، موجودی است و فقط وقتی فروخته یا مصرف شود به‌صورت بهای تمام‌شده می‌آید. برداشت شرکا هم هزینه نیست.", // NEW
  },
  net_profit: {
    label: "سود خالص",
    meaning: "آنچه پس از همه هزینه‌ها برای فروشگاه می‌ماند؛ مبنای سهم شرکا از سود.", // NEW
    how: "سود ناخالص − مغایرت هزینه پست − زیان مرجوعی و لغو − ضایعات − هزینه‌های عملیاتی.", // NEW
    formula: (p) =>
      sum(
        p.gross_profit,
        [
          [-1, p.postage_variance],
          [-1, p.refund_losses],
          [-1, p.waste_cost],
          [-1, p.operating_expenses],
        ],
        p.net_profit
      ),
  },
  postage_actual: {
    label: "پرداختی واقعی به پست", // NEW
    meaning: "جمع پرداخت‌های ثبت‌شده به اداره پست که تاریخ پرداختشان در این بازه است.", // NEW
    how: "مستقیم از سود کم نمی‌شود؛ فقط در «مغایرت هزینه پست» با تخمین‌های ثبت‌شده روی سفارش‌ها مقایسه می‌شود.", // NEW
  },
  postage_committed: {
    label: "پست ثبت‌شده روی سفارش‌های ارسال‌شده", // NEW
    meaning: `جمع هزینه پستی که روی هر سفارش ارسال‌شده ثبت شده: سفارش‌های ${ELIGIBLE} و ${st("REFUNDED")} این بازه.`, // NEW (rules §9)
    how: "مبنای «مغایرت هزینه پست» است (پرداختی واقعی به پست − همین عدد). فقط برای توضیح آمده و دوباره از سود کم نمی‌شود.", // NEW (rules §9)
  },
  refund_fee_losses: {
    label: "کارمزد از دست‌رفته در مرجوعی و لغو", // NEW
    meaning: `کارمزد سفارش‌های ${st("REFUNDED")} این بازه و سفارش‌های ${st("CANCELLED")} که کالایشان کسر شده بود.`, // NEW (rules §9)
    how: `بخش کارمزد «زیان مرجوعی و لغو» است؛ آن عدد بسته‌بندی و پست سفارش‌های ${st("REFUNDED")} را هم دارد. فقط برای توضیح آمده و دوباره از سود کم نمی‌شود. با جمع «کارمزد از دست‌رفته» در گزارش روش‌های پرداخت برابر است.`, // NEW (rules §9, §14)
  },
  order_count: {
    label: "تعداد سفارش", // NEW
    meaning: "سفارش‌هایی که درآمد و هزینه‌هایشان در این گزارش آمده.", // NEW
    how: `سفارش‌های ${ELIGIBLE} با تاریخ سفارش در این بازه. پیش‌نویس، ${st("CANCELLED")}، ${st("REFUNDED")} و ${st("VOIDED")} شمرده نمی‌شوند.`, // NEW
  },
}

/** One explanation per line of the cash statement (accounting-rules §9, cash basis). // NEW */
export const CASH_EXPLAIN: Record<CashKey, { label: string; meaning: string; how: string }> = {
  money_gateway: {
    label: "تسویه درگاه‌ها",
    meaning: "سهم سفارش‌هایی که پولشان در این بازه با تسویه درگاه رسیده است.",
    how: "برای هر سفارشِ تسویه‌شده: مبلغ مشتری منهای کارمزد، در تاریخ تسویه. سفارشِ تسویه‌نشده هنوز اینجا نیست.",
  },
  settlement_difference: {
    label: "اختلاف تسویه‌ها",
    meaning: "پولی که درگاه بیشتر یا کمتر از مبلغ مورد انتظار واریز کرده است.",
    how: "مبلغ دریافتی منهای مبلغ مورد انتظارِ تسویه‌های این بازه، در تاریخ تسویه. بین سفارش‌ها پخش نمی‌شود.",
  },
  money_direct: {
    label: "کارت‌به‌کارت و نقد",
    meaning: "سفارش‌هایی که پولشان همان موقعِ پرداخت مشتری رسیده است.",
    how: "مبلغ مشتری منهای کارمزد، در تاریخ پرداخت.",
  },
  money_consignees: {
    label: "پرداخت امانت‌دارها",
    meaning: "پولی که امانت‌دارها در این بازه داده‌اند.",
    how: "جمع پرداخت‌ها بر اساس تاریخ پرداخت.",
  },
  money_received: {
    label: "جمع پول دریافتی",
    meaning: "همه پولی که از فروش در این بازه رسیده است.",
    how: "جمع چهار سطر بالا. پولِ سفارشِ لغوشده یا مرجوعی حساب نمی‌شود، چون به مشتری برگشته است.",
  },
  advances_received: {
    label: "پیش‌دریافت (هنوز سود نیست)",
    meaning: "پولی که رسیده ولی فروشش هنوز نهایی نشده: سفارشِ «در انتظار متریال»، یا سفارشی که تاریخش بعد از این بازه است.",
    how: "از سود کنار گذاشته می‌شود و وقتی سفارش ساخته و ارسال شود، سود می‌شود.",
  },
  advances_released: {
    label: "پیش‌دریافتِ قبلی که سود شد",
    meaning: "پولی که پیش از این بازه رسیده و سفارشش در این بازه نهایی شده است.",
    how: "در دوره‌ای که سفارش ساخته و ارسال شده، به سود برمی‌گردد.",
  },
  cogs: {
    label: "بهای تمام‌شده کالای پول‌رسیده",
    meaning: "بهای همان کالاهایی که سودشان در این دوره حساب می‌شود.",
    how: "بهای ثبت‌شده روی سطرهای همان سفارش‌ها؛ در فروش امانی، سهم بهای تمام‌شده از هر پرداخت.",
  },
  packaging_cost: {
    label: "بسته‌بندی",
    meaning: "هزینه بسته‌بندیِ همان سفارش‌ها.",
    how: "هزینه ثبت‌شده روی هر سفارش.",
  },
  postage_estimated: {
    label: "هزینه پست (تخمینی)",
    meaning: "هزینه پستی که روی همان سفارش‌ها ثبت شده است.",
    how: "اختلاف آن با پرداخت واقعی به پست در سطر «مغایرت هزینه پست» می‌آید.",
  },
  profit_from_receipts: {
    label: "سود همراه دریافتی‌ها",
    meaning: "سودی که همراه پولِ رسیده آمده است.",
    how: "جمع پول دریافتی، منهای پیش‌دریافت، به‌علاوه پیش‌دریافتی که سود شد، منهای بهای تمام‌شده، بسته‌بندی و پست.",
  },
  postage_variance: {
    label: "مغایرت هزینه پست",
    meaning: "همان سطر سود و زیان، با همان تاریخ‌ها.",
    how: "پرداختی واقعی به پست منهای پست ثبت‌شده روی سفارش‌های ارسال‌شده.",
  },
  refund_losses: {
    label: "زیان مرجوعی و لغو",
    meaning: "همان سطر سود و زیان.",
    how: "هزینه‌ای که با سفارش‌های لغوشده و مرجوعی از دست رفته است، در تاریخ سفارش.",
  },
  waste_cost: {
    label: "ضایعات",
    meaning: "همان سطر سود و زیان.",
    how: "بهای ضایعات ثبت‌شده در این بازه.",
  },
  operating_expenses: {
    label: "هزینه‌های عملیاتی",
    meaning: "همان سطر سود و زیان.",
    how: "جمع هزینه‌های جاری، در تاریخ هزینه.",
  },
  distributable_profit: {
    label: "سود قابل تقسیم",
    meaning: "سودی که پولش واقعاً رسیده است.",
    how: "سود همراه دریافتی‌ها منهای مغایرت پست، زیان مرجوعی، ضایعات و هزینه‌های عملیاتی.",
  },
}
