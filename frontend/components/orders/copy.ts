/**
 * Persian copy for the orders list (design/screens/03-orders-list.md §2) and
 * order detail (04-order-detail.md §2), verbatim. Strings marked NEW are not
 * in the design: they cover states the live backend has and the design
 * didn't draw, or replace design copy that would be untrue (see the report).
 */

import { formatJalali } from "@/lib/jalali"
import { currencyLabel, formatMoney, formatMoneyNumber, formatUnitCost } from "@/lib/money"
import type { VoidRefusal } from "@/lib/order-correction"
import type { EditInputError, EditRefusal } from "@/lib/order-edit"
import { formatNumber, formatQuantity, toPersianDigits } from "@/lib/persian-numbers"

const fa = toPersianDigits

export const L = {
  // ── list: chrome ──
  subtitleMonth: (n: number, month: string) => `${fa(n)} سفارش در ${month}`,
  subtitleRange: (n: number) => `${fa(n)} سفارش در بازه انتخاب‌شده`, // NEW
  newSale: "ثبت فروش",

  // ── list: filter bar ──
  filterAria: "فیلتر سفارش‌ها",
  searchPlaceholder: "شماره فاکتور یا نام مشتری",
  searchAria: "جستجو در سفارش‌ها",
  searchAriaMobile: "جستجو",
  channelLabel: "کانال:",
  allChannels: "همه کانال‌ها",
  methodLabel: "روش پرداخت:", // NEW
  allMethods: "همه روش‌ها", // NEW
  inactiveTag: "غیرفعال", // NEW
  unknownMethod: (id: string) => `روش ${toPersianDigits(id)}`, // NEW
  settlementAria: "وضعیت تسویه", // NEW
  settleAll: "همه", // NEW
  settlePending: "تسویه‌نشده", // NEW
  settleSettled: "تسویه‌شده", // NEW
  sheetMethod: "روش پرداخت", // NEW
  sheetSettlement: "وضعیت تسویه", // NEW
  dateLabel: "تاریخ:",
  dateValue: (from: string, to: string) => `${from} تا ${to}`,
  clearFilters: "پاک کردن فیلترها",

  // ── list: date popover ──
  dateDialogAria: "انتخاب بازه تاریخ",
  presetToday: "امروز",
  presetYesterday: "دیروز",
  presetLast7: "۷ روز اخیر",
  presetLast30: "۳۰ روز اخیر",
  presetThisMonth: "این ماه",
  presetLastMonth: "ماه گذشته",
  presetYear: (year: number) => `سال ${fa(year)}`,
  presetCustom: "بازه دلخواه",
  rangeFrom: "از",
  rangeTo: "تا",
  rangeDays: (n: number) => `(${fa(n)} روز)`,
  cancel: "انصراف",
  apply: "اعمال",

  // ── list: tabs ──
  tabsAria: "وضعیت",
  tabAll: "همه",

  // ── list: totals strip ──
  pageCount: (n: number) => `این صفحه: ${fa(n)} سفارش`,
  pageCountStatus: (n: number, status: string) => `${fa(n)} سفارش «${status}» در این صفحه`,
  salesTotal: "جمع فروش:",
  profitTotal: "جمع سود:",
  get unit() {
    return currencyLabel()
  },

  // ── list: table ──
  colInvoice: "شماره فاکتور",
  colDate: "تاریخ ↓",
  colChannel: "کانال",
  colMethod: "روش پرداخت", // NEW
  colCustomer: "مشتری",
  colStatus: "وضعیت",
  get colTotal() {
    return `مبلغ کل (${currencyLabel()})`
  },
  get colProfit() {
    return `سود (${currencyLabel()})`
  },
  colActions: "عملیات",
  rowActions: "عملیات سفارش",
  viewOrder: "مشاهده سفارش",
  printInvoicePdf: "چاپ فاکتور (PDF)",
  refundOriginal: (n: string) => `فروش اولیه: ${n}`, // NEW

  // ── list: pagination ──
  pageRange: (from: number, to: number, total: number) =>
    `نمایش ${fa(from)} تا ${fa(to)} از ${fa(total)}`, // qty: row counts
  prevPage: "صفحه قبل",
  nextPage: "صفحه بعد",
  pageSizeLabel: "تعداد در هر صفحه", // NEW

  // ── list: mobile ──
  mobileCount: (n: number) => `${fa(n)} سفارش`,
  mobileMore: (n: number) => `نمایش ${fa(n)} سفارش بعدی`,
  mobileProfit: (v: string) => `سود ${v}`,
  mobileProfitNone: "سود: —",
  filtersChip: "فیلترها",
  allStatuses: "همه وضعیت‌ها",
  sheetTitle: "فیلترها",
  sheetClear: "پاک کردن همه",
  sheetStatus: "وضعیت",
  sheetChannel: "کانال",
  sheetDate: "بازه تاریخ",
  segLast7: "۷ روز",
  segLast30: "۳۰ روز اخیر", // NEW
  segThisMonth: "این ماه",
  segCustom: "دلخواه",
  sheetFrom: "از ",
  sheetTo: "تا ",
  sheetApply: "نمایش سفارش‌ها", // NEW (design's «نمایش ۱۰ سفارش» needs a preview count)
  close: "بستن",

  // ── list: states ──
  filteredEmptyTitle: "هیچ سفارشی با این فیلترها پیدا نشد",
  filteredEmptyBody: "وضعیت یا بازه تاریخ را تغییر دهید.",
  filteredEmptyAction: "پاک کردن فیلترها",

  // ── list: bulk «پرداخت‌شده» → «تکمیل‌شده» (NEW) ──
  selectRow: (invoice: string) => `انتخاب سفارش ${invoice}`, // NEW
  selectShown: "انتخاب همه سفارش‌های نمایش‌داده‌شده", // NEW
  selectShownMobile: "انتخاب همه", // NEW
  bulkSelected: (n: number) => `${fa(n)} سفارش انتخاب شده`, // NEW
  bulkAction: "تغییر به «تکمیل‌شده»", // NEW
  bulkClear: "لغو انتخاب", // NEW
  bulkIneligible: (n: number) =>
    `${fa(n)} سفارش از انتخاب‌ها در وضعیت «پرداخت‌شده» نیست یا در انتظار متریال است؛ این تغییر فقط برای سفارش‌های پرداخت‌شده و ارسال‌شدنی ممکن است.`, // NEW
  awaitingFilter: "در انتظار متریال", // NEW
  awaitingFilterCount: (n: number) => `در انتظار متریال (${fa(n)})`, // NEW
  awaitingOpen: "باز کردن صفحهٔ در انتظار متریال", // NEW
  bulkTooMany: (max: number) => `حداکثر ${fa(max)} سفارش را می‌توان یکجا تغییر داد.`, // NEW
  bulkConfirmTitle: (n: number) => `تکمیل ${fa(n)} سفارش`, // NEW
  bulkConfirmSubtitle: "وضعیت این سفارش‌ها از «پرداخت‌شده» به «تکمیل‌شده» تغییر می‌کند.", // NEW
  bulkConfirmNote: "فقط وضعیت عوض می‌شود؛ موجودی، مبلغ‌ها، تاریخ پرداخت و تسویه تغییری نمی‌کنند.", // NEW
  bulkInvoices: "شماره فاکتورها", // NEW
  bulkConfirm: "تغییر وضعیت", // NEW
  bulkDone: (n: number) => `${fa(n)} سفارش تکمیل شد`, // NEW
  bulkFailed: "تغییر وضعیت انجام نشد؛ دوباره تلاش کنید.", // NEW
  bulkStaleTitle: "هیچ سفارشی تغییر نکرد", // NEW
  bulkStale: (n: number) =>
    `${fa(n)} سفارش دیگر در وضعیت «پرداخت‌شده» نیست. فهرست دوباره خوانده شد؛ انتخاب را از نو انجام دهید.`, // NEW
  emptySubtitle: "هنوز سفارشی ندارید",
  emptyTitle: "هنوز سفارشی ثبت نشده",
  emptyBody: "هر فروشی که ثبت کنید با شماره فاکتور، کانال، وضعیت، مبلغ و سود این‌جا فهرست می‌شود.",
  emptyBodyMobile: "هر فروشی که ثبت کنید این‌جا فهرست می‌شود.",
  emptyCta: "ثبت اولین فروش",
  errorTitle: "فهرست سفارش‌ها بارگذاری نشد",
  errorTitleMobile: "سفارش‌ها بارگذاری نشد",
  errorBody: "سرور پاسخ نداد. فیلترهای شما حفظ شده‌اند؛ دوباره تلاش کنید.",
  errorBodyMobile: "سرور پاسخ نداد. فیلترهای شما حفظ شده‌اند.",
  retry: "تلاش دوباره",
} as const

export const D = {
  // ── detail: header ──
  crumbParent: "سفارش‌ها",
  customer: "مشتری: ",
  registered: (when: string) => `ثبت: ${when}`,
  editWaitingNote:
    "این سفارش در انتظار متریال است: ویرایش اقلام، تعداد، قیمت و بسته‌بندی چیزی از موجودی کم یا زیاد نمی‌کند و بهای تمام‌شده هنگام «ساخت و ارسال» ثبت می‌شود. هزینهٔ پست هم همان زمان با برآورد همان روز ثبت می‌شود و اینجا قابل ویرایش نیست.", // NEW
  editNoStockEffect: "اثر روی موجودی: ندارد (این سفارش در انتظار متریال است؛ موجودی هنگام «ساخت و ارسال» کم می‌شود).", // NEW
  madeOn: (when: string) => `زمان فروش: ${when}`, // NEW: the sale moment of an order that waited for materials
  packaging: (name: string) => `بسته‌بندی: ${name}`,
  noPackaging: "بدون بسته‌بندی", // NEW (design only drew an order with a kit)
  unknownKit: "کیت بسته‌بندی", // NEW (kit no longer in the active catalog)
  total: "مبلغ کل",
  transitionsLabel: "تغییر وضعیت به:",
  mobileTransition: (status: string) => `تغییر وضعیت به ${status}`,
  print: "چاپ فاکتور",
  cancelOrder: "لغو سفارش",
  refundOrder: "ثبت مرجوعی",
  sensitive: "عملیات حساس",
  terminalCompleted: "سفارش تکمیل شده است.",
  // ── COMPLETED → PAID (marked completed but not sent) ──
  backToPaid: "بازگشت به پرداخت‌شده", // NEW
  backTitle: (inv: string) => `برگرداندن سفارش ${inv} به «پرداخت‌شده»؟`, // NEW
  backBody: "فقط وضعیت سفارش عوض می‌شود. موجودی، مبلغ‌ها، تاریخ پرداخت، کارمزد و تسویه تغییری نمی‌کنند.", // NEW
  backNext: "بعد از آن می‌توانید سفارش را لغو کنید یا دوباره تکمیل‌شده کنید.", // NEW
  backConfirm: "برگرداندن به پرداخت‌شده", // NEW
  terminalCancelled: "سفارش لغو شده؛ عملیاتی باقی نمانده.",
  terminalRefunded: "مرجوعی ثبت شده؛ عملیاتی باقی نمانده.",
  terminalVoided: "این سفارش باطل شده؛ عملیاتی باقی نمانده.", // NEW
  voidOrder: "باطل‌کردن سفارش", // NEW

  // ── detail: items ──
  itemsCard: "اقلام سفارش",
  itemsCaption: (rows: number, units: number) => `${fa(rows)} ردیف · ${fa(units)} عدد`,
  colProduct: "محصول",
  colQty: "تعداد",
  colUnitPrice: "قیمت واحد",
  colDiscount: "تخفیف",
  get colLineTotal() {
    return `جمع (${currencyLabel()})`
  },
  discountReason: (reason: string) => `تخفیف: ${reason}`,
  mobileQty: (qty: number, price: number) => `${formatNumber(qty)} × ${formatMoney(price)}`,
  mobileDiscount: (amount: number, reason: string | null) =>
    `تخفیف ${formatMoney(-amount)}${reason ? ` (${reason})` : ""}`,

  // ── detail: customer block ──
  customerBlock: "پرداختی مشتری (روی فاکتور)",
  itemsGross: "جمع اقلام",
  discount: "تخفیف ردیف‌ها", // NEW
  orderDiscount: "تخفیف کل فاکتور", // NEW
  orderDiscountNote: (percent: string | null, reason: string | null) =>
    [percent && `${percent}٪`, reason].filter(Boolean).join(" · "), // NEW
  editOrderDiscountValue: (amount: string, note: string) => (note ? `${amount} (${note})` : amount), // NEW
  shipping: "هزینه ارسال",

  // ── detail: internal card ──
  internalCard: "بهای تمام‌شده و سود",
  internalCaption: "داخلی",
  revenue: "درآمد سفارش",
  cogs: "بهای تمام‌شده کالا",
  packagingRow: (name: string) => `بسته‌بندی · ${name}`,
  postage: "پست",
  postageMobile: "پست (تخمینی)",
  estimatedChip: "تخمینی",
  postageHint: (window: number) => `جمع پرداختی ÷ جمع سفارش‌ها در ${fa(window)} پرداخت اخیر`,
  postageHintShort: "جمع پرداختی ÷ جمع سفارش‌ها",
  fee: "کارمزد تراکنش",
  payBlock: "پرداخت و تسویه", // NEW
  payMethod: "روش پرداخت", // NEW
  payNone: "بدون روش پرداخت", // NEW
  payRef: "شماره پیگیری", // NEW
  paidDate: "تاریخ پرداخت", // NEW
  expectedDate: "تاریخ مورد انتظار تسویه", // NEW
  settleState: "وضعیت تسویه", // NEW
  unsettled: "تسویه‌نشده", // NEW
  settled: (n: number) => `تسویه‌شده (تسویه شماره ${formatNumber(n)})`, // NEW
  notPaidYet: "هنوز پرداخت نشده", // NEW
  changePaidDate: "تغییر تاریخ پرداخت", // NEW
  paidDateLabel: "تاریخ پرداخت", // NEW
  paidDateHelp: "روزی که مشتری پول را پرداخت کرد؛ تاریخ آینده مجاز نیست.", // NEW
  today: "امروز", // NEW
  paidTitle: (status: string) => `پرداخت شد — تغییر وضعیت به «${status}»؟`, // NEW
  paidBody: "این سفارش حالا پرداخت‌شده حساب می‌شود. روز پرداخت را مشخص کنید؛ تاریخ مورد انتظار تسویه از روی آن حساب می‌شود.", // NEW
  paidConfirm: (status: string) => `ثبت به‌عنوان «${status}»`, // NEW
  changePaidTitle: "تغییر تاریخ پرداخت", // NEW
  changePaidBody: "تاریخ مورد انتظار تسویه و ماه تسویه این سفارش با تاریخ جدید دوباره حساب می‌شوند؛ کارمزد تغییری نمی‌کند.", // NEW
  changePaidConfirm: "ذخیره تاریخ", // NEW
  toastPaidDate: "تاریخ پرداخت تغییر کرد", // NEW
  profit: "سود این سفارش",
  profitMobile: "سود",
  loss: "زیان این سفارش",
  margin: "حاشیه سود",
  shipEcon: (charged: string, cost: string) => `ارسال: دریافتی ${charged} − هزینه ${cost} =`,
  // NEW: status-specific internal states the design never drew
  draftNote: "پیش‌نویس هنوز کالا و بسته‌بندی را کسر نکرده؛ بهای تمام‌شده و هزینه‌ها هنگام تغییر وضعیت ثبت می‌شوند.",
  cancelledNote: "این سفارش لغو شده و در فروش و سود حساب نمی‌شود.",
  cancelLoss: "زیان لغو: کارمزد تراکنش",
  refundOriginal: "سود فروش اولیه",
  refundOriginalNote: "سود ثبت‌شده هنگام فروش؛ بدون تغییر.",
  refundLoss: "زیان مرجوعی",
  refundLossBreakdown: (pack: number, post: number, fee: number) =>
    `بسته‌بندی ${formatMoneyNumber(pack)} + پست ${formatMoneyNumber(post)} + کارمزد ${formatMoneyNumber(fee)} ${currencyLabel()}`,

  // ── detail: actions feedback (NEW) ──
  toastStatus: (status: string) => `وضعیت سفارش به «${status}» تغییر کرد`,
  toastCancelled: "سفارش لغو شد",
  toastRefunded: "مرجوعی ثبت شد",
  toastBody: "موجودی و گزارش‌ها به‌روز شدند.",
  conflict: "وضعیت این سفارش در این فاصله تغییر کرده بود؛ وضعیت فعلی نمایش داده شده است.",
  actionFailed: "تغییر وضعیت انجام نشد",

  // ── commit confirm (NEW: design has no confirmation for leaving DRAFT) ──
  commitTitle: (status: string) => `تغییر وضعیت به «${status}»؟`,
  commitBody:
    "پیش‌نویس هنوز موجودی را رزرو نکرده است. با این تغییر، کالا و بسته‌بندی همین حالا از موجودی کم می‌شوند؛ برای واحدهای ساخت‌به‌سفارشی که موجودی ندارند، متریال ساخت آن‌ها هم از موجودی متریال کم می‌شود. بهای تمام‌شده، بسته‌بندی و هزینه پست روی سفارش ثبت می‌شوند.",
  commitConfirm: (status: string) => `تغییر به ${status}`,

  // ── cancel dialog ──
  cancelTitle: (inv: string) => `لغو سفارش ${inv}؟`,
  cancelSubtitle: (status: string) => `این سفارش «${status}» است و هنوز ارسال نشده. با لغو:`,
  cancelSubtitleDraft: (status: string) => `این سفارش «${status}» است. با لغو:`, // NEW
  effDraftNothing: "پیش‌نویس موجودی رزرو نکرده بود؛ چیزی به موجودی برنمی‌گردد.", // NEW
  effNoPostageLead: "بدون هزینه پست:",
  effNoPostageBody: "سفارش ارسال نشده، پس هزینه پستی ثبت نمی‌شود.",
  effFeeLead: "تنها زیان، کارمزد تراکنش است:",
  effFeeBody: "به‌عنوان زیان ثبت می‌شود.",
  effNoLossLead: "بدون زیان:", // NEW
  effNoLossBody: "این سفارش کارمزد تراکنش نداشته، پس زیانی ثبت نمی‌شود.", // NEW
  effMoneyLead: "پول مشتری:",
  // Reworded: the app records no money movement (design said «…ثبت می‌شود»).
  effMoneyBody: "دریافت‌شده باید به مشتری بازگردانده شود؛ این کار بیرون از برنامه انجام می‌شود.",
  effReportsLead: "گزارش‌ها:",
  effReportsBody: (month: string) =>
    `این سفارش از فروش و سود ${month} حذف می‌شود و وضعیت آن «لغوشده» می‌شود.`,
  effReportsDraft: "این پیش‌نویس در گزارش‌ها نبود؛ فقط وضعیت آن «لغوشده» می‌شود.", // NEW
  cancelWrongEntry: "اگر این فروش اشتباه ثبت شده، از «باطل‌کردن سفارش» استفاده کنید.", // NEW
  cancelReasonLabel: "دلیل لغو",
  cancelReasonPlaceholder: "مثلاً: مشتری منصرف شد",
  // NEW: the API stores the reason in the stock-movement notes, not a history.
  reasonHelp: "در یادداشت برگشت موجودی این سفارش ذخیره می‌شود.",
  irreversible: "این کار برگشت‌پذیر نیست.",

  // ── refund dialog ──
  refundTitle: (inv: string) => `ثبت مرجوعی برای ${inv}`,
  refundSubtitle: "کالا برگشت داده شده است. با ثبت مرجوعی، وضعیت سفارش «مرجوعی» می‌شود و:",
  effOnlyProductsLead: "فقط کالا به موجودی برمی‌گردد:",
  effLossLead: "این مبالغ زیان این سفارش می‌شوند:",
  effLossBody: (pack: number, post: number, fee: number, total: number) =>
    `بسته‌بندی ${formatMoneyNumber(pack)} + پست ${formatMoneyNumber(post)} + کارمزد تراکنش ${formatMoneyNumber(fee)} = ${formatMoney(total)}.`,
  effBoxNotReturned: "جعبه مصرف‌شده به موجودی برنمی‌گردد.",
  effRefundMoneyLead: "بازپرداخت پول به مشتری بیرون از برنامه انجام می‌شود.",
  effRefundMoneyBody: "این‌جا مبلغی ثبت نمی‌شود؛ فقط وضعیت سفارش و دلیل آن ذخیره می‌شود.",
  refundReasonLabel: "دلیل مرجوعی",
  refundReasonPlaceholder: "مثلاً: کالا آسیب‌دیده رسید",
  optional: "(اختیاری)",

  // ── void dialog (NEW: accounting-rules section 20) ──
  voidFirstLine: "برای فروشی که اشتباه ثبت شده. اگر مشتری سفارش را لغو کرده، از «لغو سفارش» استفاده کنید.", // NEW
  voidTitle: (inv: string) => `باطل‌کردن سفارش ${inv}؟`, // NEW
  voidSubtitle: "با باطل‌کردن:", // NEW
  voidProductsLead: "کالا به موجودی برمی‌گردد:", // NEW
  // What a cancel, a refund, a void and a correction put back, read from the preview of the same open lots the operation writes.
  stockMadeLead: "متریال ساخت هنگام فروش به موجودی برمی‌گردد:", // NEW
  stockPackLead: "متریال بسته‌بندی به موجودی برمی‌گردد:", // NEW
  returnLoading: "در حال بررسی آنچه به موجودی برمی‌گردد…", // NEW
  returnPreviewFailed: "آنچه به موجودی برمی‌گردد خوانده نشد؛ دوباره تلاش کنید.", // NEW
  voidNothingBack: "این سفارش کالا یا متریالی از موجودی کم نکرده بود؛ چیزی برنمی‌گردد.", // NEW
  voidCostLead: "بهای واحد تغییر می‌کند:", // NEW
  voidCost: (name: string, before: number, after: number, costPer: number) =>
    `«${name}» از ${formatUnitCost(before, costPer)} به ${formatUnitCost(after, costPer)}`, // NEW
  voidLegacyLead: "با بهای فعلی برمی‌گردند:", // NEW
  voidLegacyCost: (names: string) =>
    `${names}؛ این سفارش پیش از ثبت بهای زمان فروش روی موجودی ثبت شده، پس بهای این اقلام تغییر نمی‌کند.`, // NEW
  voidReportsBody: (month: string, total: number, profit: number) =>
    `از فروش و سود ${month} حذف می‌شود: مبلغ ${formatMoney(total)}، سود ${formatMoney(profit)}.`, // NEW
  cancelSubtitleAwaiting: (status: string) => `سفارش «${status}» و در انتظار متریال است؛ چیزی از موجودی کم نشده بود.`, // NEW
  effAwaitingStockLead: "موجودی:", // NEW
  effAwaitingStockBody: "چیزی به موجودی برنمی‌گردد، چون هنوز کم نشده بود.", // NEW
  effAwaitingFee: (fee: number) =>
    `کارمزد ${formatMoney(fee)} زیان حساب می‌شود (در روز لغو)؛ درگاه پرداخت آن را برنمی‌گرداند.`, // NEW
  effAwaitingReports: "این سفارش تا حالا در هیچ گزارشی حساب نشده؛ فقط کارمزد پرداخت‌شده در روز لغو، زیان ثبت می‌شود.", // NEW
  voidAwaitingReports: "این سفارش در انتظار متریال است و در هیچ گزارشی حساب نشده؛ با ابطال، گزارش‌ها تغییری نمی‌کنند.", // NEW
  awaitingProfitNote: "سود پس از «ساخت و ارسال» مشخص می‌شود؛ تا آن زمان بهای تمام‌شده ثبت نشده است.", // NEW
  voidFeeLead: "کارمزد زیان حساب نمی‌شود:", // NEW
  voidFeeBody: (fee: number) => `${formatMoney(fee)}؛ این فروش انجام نشده بوده است.`, // NEW
  voidPendingLead: "تسویه:", // NEW
  voidPendingBody: "از تسویه‌های در انتظار خارج می‌شود.", // NEW
  voidKeptLead: "سابقه:", // NEW
  voidKeptBody: "وضعیت سفارش «باطل‌شده» می‌شود؛ خودِ سفارش، اقلام و شماره فاکتورش برای سابقه می‌مانند.", // NEW
  voidReasonLabel: "دلیل باطل‌کردن", // NEW
  voidReasonPlaceholder: "مثلاً: محصول اشتباه ثبت شد", // NEW
  voidReasonHelp: "روی سفارش ذخیره می‌شود.", // NEW
  voidLoading: "در حال بررسی اثر باطل‌کردن…", // NEW
  voidPreviewFailed: "اثر باطل‌کردن خوانده نشد؛ دوباره تلاش کنید.", // NEW
  toastVoided: "سفارش باطل شد", // NEW
  voidRefusal: (r: VoidRefusal): string => {
    switch (r.kind) {
      case "voided":
        return "این سفارش قبلاً باطل شده است."
      case "returned":
        return "برای این سفارش لغو یا مرجوعی ثبت شده؛ باطل‌کردن آن ممکن نیست."
      case "draft":
        return "پیش‌نویس چیزی ثبت نکرده؛ برای کنار گذاشتن آن «لغو سفارش» را بزنید."
      case "settled":
        return r.settlementId == null
          ? "این سفارش در یک تسویه آمده و پولش دریافت شده؛ باطل‌کردن آن ممکن نیست."
          : `این سفارش در تسویهٔ شمارهٔ ${formatNumber(r.settlementId)} آمده و پولش دریافت شده؛ باطل‌کردن آن ممکن نیست.`
      case "closed":
        return `دورهٔ تا ${formatJalali(r.periodEnd)} بسته شده؛ فروش‌های این روزها دیگر تغییر نمی‌کند.`
      case "stocktake":
        return `«${r.itemName}» بعد از این فروش در شمارش موجودی ${formatJalali(r.stocktakeDate)} شمرده شده است. لغو، باطل‌کردن یا اصلاح، کالای این سفارش را به موجودی برمی‌گرداند و آن شمارش دوبار حساب می‌شود. برای تاریخ، روش پرداخت، هزینهٔ ارسال یا پست از «ویرایش سفارش» استفاده کنید.`
      case "reason":
        return "دلیل باطل‌کردن را بنویسید."
      case "notAllowed":
        if (r.status === "CANCELLED" || r.status === "REFUNDED") return "برای این سفارش قبلاً لغو یا مرجوعی ثبت شده است."
        return r.target === "REFUNDED"
          ? "مرجوعی فقط برای سفارش پرداخت‌شده یا تکمیل‌شده ثبت می‌شود."
          : "لغو فقط برای پیش‌نویس، در انتظار یا پرداخت‌شده ممکن است؛ سفارش تکمیل‌شده را مرجوع یا باطل کنید."
    }
  }, // NEW

  // ── voided order and its correction (NEW) ──
  voidedTitle: "این سفارش باطل شده است", // NEW
  voidedWhen: (when: string) => `باطل‌شده در ${when}`, // NEW
  voidedReason: (reason: string) => `دلیل: ${reason}`, // NEW
  voidedNote: "در هیچ گزارش، سود، تسویه یا سهم شرکا حساب نمی‌شود؛ کالای آن به موجودی برگشته است.", // NEW
  replacedByLead: "سفارش جایگزین:", // NEW
  replacesLead: "این سفارش اصلاحِ این فاکتور است:", // NEW
  replacesVoided: "(باطل‌شده)", // NEW

  // ── states ──
  notFoundTitle: (inv: string | null) => (inv ? `سفارش ${inv} پیدا نشد` : "سفارش پیدا نشد"),
  notFoundTitleMobile: "سفارش پیدا نشد",
  notFoundBody:
    "ممکن است نشانی اشتباه باشد یا ارتباط با سرور قطع شده باشد. اگر این سفارش را تازه ثبت کرده‌اید، چند لحظه بعد دوباره تلاش کنید.",
  notFoundBodyMobile: "ممکن است ارتباط قطع شده باشد. دوباره تلاش کنید.",
  backToOrders: "بازگشت به سفارش‌ها",
  // ── light edit «ویرایش سفارش» (NEW) ──
  editOrder: "ویرایش سفارش", // NEW
  editTitle: (inv: string) => `ویرایش سفارش ${inv}`, // NEW
  editReview: "بررسی تغییرات", // NEW
  editSave: "ذخیره تغییرات", // NEW
  editBack: "بازگشت به فرم", // NEW
  editNoChange: "چیزی تغییر نکرده است.", // NEW
  editLoading: "در حال بررسی اثر تغییرات…", // NEW
  editPreviewFailed: "اثر تغییرات خوانده نشد؛ دوباره تلاش کنید.", // NEW
  editReviewLead: "این تغییرات ذخیره می‌شوند:", // NEW
  editFiguresLead: "اثر روی حساب‌ها:", // NEW
  editBefore: "قبل", // NEW
  editAfter: "بعد", // NEW
  editNone: "—", // NEW
  toastEdited: "سفارش ویرایش شد", // NEW
  editLockedSettled: "این سفارش تسویه شده؛ تاریخ، روش پرداخت و هزینهٔ ارسال و تخفیف‌ها دیگر تغییر نمی‌کنند. هزینهٔ پست، مشتری و یادداشت هنوز قابل ویرایش‌اند.", // NEW
  editLockedStatus: "برای این وضعیت فقط مشتری، شمارهٔ پیگیری و یادداشت قابل ویرایش‌اند.", // NEW
  editPaidFollows: "تاریخ پرداخت هم همراه تاریخ سفارش جابه‌جا شد؛ در صورت نیاز تغییرش دهید.", // NEW
  editOrderDateLabel: "تاریخ سفارش", // NEW
  editMethodLabel: "روش پرداخت", // NEW
  editMethodNone: "بدون روش پرداخت", // NEW
  editMethodHelp: "کارمزد با قانون فعلی این روش دوباره حساب می‌شود.", // NEW
  editReferenceLabel: "شمارهٔ پیگیری پرداخت", // NEW
  editShippingLabel: "هزینهٔ ارسال (از مشتری)", // NEW
  editShippingHelp: "جمع فاکتور و کارمزد تغییر می‌کنند؛ فاکتور را دوباره چاپ کنید.", // NEW
  editPostageLabel: "هزینهٔ پست (هزینهٔ فروشگاه)", // NEW
  editPostageHelp: "فقط سود این سفارش تغییر می‌کند.", // NEW
  editCustomerLabel: "نام مشتری", // NEW
  editNotesLabel: "یادداشت", // NEW
  editNoKit: "بدون بسته‌بندی", // NEW
  editReviewSubtitle: "اثر تغییرات پیش از ذخیره؛ تا ذخیره نکنید چیزی عوض نمی‌شود.", // NEW
  editLineLabel: (change: "added" | "removed" | "changed", name: string) =>
    change === "added" ? `ردیف اضافه‌شده: «${name}»` : change === "removed" ? `ردیف حذف‌شده: «${name}»` : `تعداد، قیمت و تخفیف «${name}»`, // NEW
  editLineGone: "حذف می‌شود", // NEW
  editLineNew: "ردیف تازه", // NEW
  editLineValue: (qty: number, unitPrice: number, discount: number) =>
    `${formatNumber(qty)} × ${formatMoney(unitPrice)}` + (discount > 0 ? `، تخفیف ${formatMoney(discount)}` : ""), // NEW
  editStockLead: "اثر روی موجودی (بهای واحد قبل ← بعد):", // NEW
  editUnitProduct: "عدد", // NEW
  editReasons: (parts: string[]) => parts.join(" · "), // NEW
  editReasonPart: (reason: string, out: string, back: string): string => {
    const name = ({ SALE: "کالای آماده", PRODUCTION_CONSUMPTION: "متریال ساخت", PACKAGING: "بسته‌بندی" } as Record<string, string>)[reason] ?? reason
    return `${name}: ${out} خارج، ${back} برمی‌گردد`
  }, // NEW
  editStockLine: (name: string, out: string, back: string, unit: string) =>
    `«${name}»: ${out} ${unit} خارج، ${back} ${unit} برمی‌گردد`, // NEW
  editCounted: (day: string) => `شمرده‌شده در شمارش ${day}؛ موجودی تغییر نمی‌کند و فقط بهای سفارش عوض می‌شود.`, // NEW
  editShortStock: (name: string, needed: number, available: number) =>
    `موجودی «${name}» کافی نیست: ${formatQuantity(needed)} لازم است و ${formatQuantity(available)} موجود است.`, // NEW
  editFieldName: (field: string): string =>
    ({
      order_date: "تاریخ سفارش",
      payment_method_id: "روش پرداخت",
      transaction_fee: "کارمزد",
      payment_reference: "شمارهٔ پیگیری",
      paid_date: "تاریخ پرداخت",
      shipping_charge: "هزینهٔ ارسال",
      postage_cost: "هزینهٔ پست",
      customer_name: "نام مشتری",
      notes: "یادداشت",
      packaging_kit_id: "بسته‌بندی",
    })[field] ?? field, // NEW
  editFigureName: (figure: string): string =>
    ({
      order_day: "روز فروش در گزارش‌ها",
      customer_total: "جمع فاکتور",
      transaction_fee: "کارمزد",
      profit: "سود سفارش",
      expected_settlement_date: "تاریخ مورد انتظار تسویه",
      paid_date: "تاریخ پرداخت",
      settlement_amount: "مبلغ در انتظار تسویه",
      cogs: "بهای تمام‌شدهٔ کالا",
      packaging_cost: "هزینهٔ بسته‌بندی",
    })[figure] ?? figure, // NEW
  editRefusal: (r: EditRefusal): string => {
    switch (r.kind) {
      case "voided":
        return "این سفارش باطل شده و دیگر ویرایش نمی‌شود."
      case "notAllowed":
        return "در این وضعیت تاریخ و مبلغ‌های سفارش تغییر نمی‌کنند؛ فقط مشتری، شمارهٔ پیگیری و یادداشت."
      case "notPaid":
        return "این سفارش هنوز پرداخت نشده و تاریخ پرداخت ندارد."
      case "settled":
        return r.settlementId == null
          ? "این سفارش تسویه شده؛ تاریخ، روش پرداخت و هزینهٔ ارسال آن دیگر تغییر نمی‌کند."
          : `این سفارش در تسویهٔ شمارهٔ ${formatNumber(r.settlementId)} آمده؛ تاریخ، روش پرداخت و هزینهٔ ارسال آن دیگر تغییر نمی‌کند.`
      case "closed":
        return `دورهٔ تا ${formatJalali(r.periodEnd)} بسته شده؛ مبلغ و تاریخ فروش‌های این روزها دیگر تغییر نمی‌کند.`
      case "month":
        return r.jalaliYear != null && r.jalaliMonth != null
          ? `ماه ${fa(r.jalaliMonth)}/${fa(r.jalaliYear)} این روش پرداخت تسویه شده؛ تاریخ پرداخت یا روش دیگری انتخاب کنید.`
          : "ماه این تاریخ پرداخت برای این روش تسویه شده؛ تاریخ یا روش دیگری انتخاب کنید."
      case "recipeChanged":
        return r.changedAt
          ? `دستور تولید «${r.productName}» بعد از این فروش تغییر کرده (${formatJalali(r.changedAt.slice(0, 10))})؛ متریال تعدادهای ساخته‌شده را نمی‌توان با دستور تازه برگرداند.`
          : `دستور تولید «${r.productName}» در زمان این فروش ثبت نشده؛ متریال تعدادهای ساخته‌شده را نمی‌توان با دستور فعلی برگرداند.`
      case "inactiveProduct":
        return `«${r.productName}» بایگانی شده و تعداد بیشتری از آن به سفارش اضافه نمی‌شود؛ کم‌کردن تعداد ممکن است.`
      case "noCost":
        return `بهای واحد «${r.productName}» ثبت نشده؛ تا ثبت بها نمی‌توان از آن به سفارش اضافه کرد.`
      case "noRecipe":
        return `«${r.productName}» دستور تولید ندارد؛ برای ساخت تعداد بیشتر دستور تولید لازم است.`
    }
  }, // NEW
  editInputText: (e: EditInputError): string => {
    switch (e.kind) {
      case "futureDate":
        return e.field === "paid_date"
          ? "تاریخ پرداخت در آینده است؛ روزی تا امروز انتخاب کنید."
          : e.field === "order_date"
            ? "تاریخ سفارش در آینده است؛ روزی تا امروز انتخاب کنید."
            : "یکی از تاریخ‌ها در آینده است؛ روزی تا امروز انتخاب کنید."
      case "methodInactive":
        return "روش پرداخت انتخاب‌شده غیرفعال است؛ روش دیگری انتخاب کنید."
      case "methodRequired":
        return "سفارش باید روش پرداخت داشته باشد."
      case "kit":
        return "بسته‌بندی انتخاب‌شده پیدا نشد یا غیرفعال است؛ بسته‌بندی دیگری انتخاب کنید."
      case "duplicate":
        return `ردیف ${formatNumber(e.line)}: این محصول بیش از یک بار در سفارش آمده؛ هر محصول یک ردیف دارد.`
      case "line":
        return e.part === "discount_amount"
          ? `ردیف ${formatNumber(e.line)}: تخفیف از جمع ردیف بیشتر است.`
          : e.part === "quantity"
            ? `ردیف ${formatNumber(e.line)}: تعداد باید عدد صحیح و دست‌کم ۱ باشد.`
            : e.part === "unit_price"
              ? `ردیف ${formatNumber(e.line)}: قیمت واحد معتبر نیست.`
              : e.part === "product"
                ? `ردیف ${formatNumber(e.line)}: محصول معتبر نیست.`
                : `ردیف ${formatNumber(e.line)}: مقدار معتبر نیست.`
      case "orderDiscount":
        return e.tooLarge ? "تخفیف کل فاکتور از جمع اقلام بیشتر است." : "تخفیف کل فاکتور معتبر نیست."
      case "discountReason": {
        const where = e.line == null ? "تخفیف کل فاکتور" : `ردیف ${formatNumber(e.line)}`
        return e.name ? `${where}: دلیل «${e.name}» غیرفعال است؛ دلیل دیگری انتخاب کنید.` : `${where}: دلیل تخفیف پیدا نشد.`
      }
      case "feeAmount":
        return "کارمزد واردشده معتبر نیست."
      case "notFound":
        return "سفارش یا یکی از موردهای انتخاب‌شده پیدا نشد."
      case "other":
        return "یکی از مقدارهای واردشده معتبر نیست؛ فرم را بررسی کنید."
    }
  }, // NEW
} as const
