/**
 * Consignment («امانی», docs/accounting-rules.md section 24) screen copy. Labels agreed with the owner: «امانت‌دار»
 * (the person), «تحویل امانی» (hand-over), «برگشت به انبار» (return), «بدهی امانی» (balance), «فروش امانی» (a sold
 * record; button «ثبت فروش امانی»), «برگرداندن فروش» (undo a sold record). Every string is new: marked once here.
 * Money in a string goes through formatMoney at the call site (getters/functions, never a hard-coded unit).
 */
import { formatMoney } from "@/lib/money"
import { formatNumber, toPersianDigits } from "@/lib/persian-numbers"
import type { ConsignmentErrorKind } from "@/lib/consignment"
import type { PaymentStatus } from "@/lib/consignment"

// NEW (the whole file)
export const C = {
  menu: "امانی",
  channel: "امانی",
  person: "امانت‌دار",
  close: "بستن",
  cancel: "انصراف",
  save: "ذخیره",
  loadingAria: "در حال بارگذاری",
  today: "امروز",
  optional: "اختیاری",
  back: "بازگشت",

  // ---- the list
  search: "جستجوی نام یا تلفن",
  searchAria: "جستجو",
  newConsignee: "امانت‌دار جدید",
  newHandover: "تحویل امانی",
  colName: "امانت‌دار",
  colDiscount: "تخفیف پیش‌فرض",
  colUnits: "کالای نزد او",
  colValueCost: "ارزش به بها",
  colValuePrice: "ارزش به قیمت امانی",
  colOwed: "بدهی امانی",
  inactive: "غیرفعال",
  showInactive: "نمایش غیرفعال‌ها",
  totalOwed: "مجموع بدهی امانی",
  totalOut: "کالای بیرون از انبار",
  noOwed: "بدهی ندارد",
  emptyTitle: "هنوز امانت‌داری ثبت نشده",
  emptyBody: "کسی که کالا را برای فروش می‌برد و بعداً پولش را می‌دهد، امانت‌دار است. او را ثبت کنید تا کالا را به او تحویل دهید.",
  emptyBodyMobile: "امانت‌دار را ثبت کنید و کالا را به او تحویل دهید.",
  emptyCta: "افزودن امانت‌دار",
  noMatch: (q: string) => `امانت‌داری با «${q}» پیدا نشد.`,
  clearSearch: "پاک کردن جستجو",
  errorTitle: "فهرست امانت‌داران بارگذاری نشد",
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.",
  retryLabel: "تلاش دوباره",
  units: (n: number) => `${formatNumber(n)} عدد`,
  edit: "ویرایش",

  // ---- the consignee drawer
  drawerNew: "امانت‌دار جدید",
  drawerEdit: "ویرایش امانت‌دار",
  fieldName: "نام",
  fieldDiscount: "تخفیف پیش‌فرض (درصد)",
  discountHelp: "قیمت امانی هر کالا = قیمت فروش منهای این درصد. در هر تحویل می‌توانید آن را تغییر دهید.",
  discountInvalid: "درصد را بین ۰ تا ۱۰۰ و حداکثر با دو رقم اعشار وارد کنید.",
  fieldPhone: "شماره تماس",
  fieldNotes: "یادداشت",
  fieldActive: "فعال",
  activeHelp: "امانت‌دار غیرفعال تحویل جدید نمی‌گیرد، اما می‌تواند کالا برگرداند و پرداخت کند.",
  nameRequired: "نام امانت‌دار را وارد کنید.",
  toastCreated: (n: string) => `امانت‌دار «${n}» ثبت شد`,
  toastUpdated: (n: string) => `تغییرات «${n}» ذخیره شد`,

  // ---- the consignee page
  crumbParent: "امانی",
  notFoundTitle: "این امانت‌دار پیدا نشد",
  notFoundBody: "شاید حذف یا آدرس اشتباه باشد. به فهرست برگردید.",
  tileOwed: "بدهی امانی",
  tileOut: "کالای نزد او",
  tileOutCost: "ارزش به بها",
  tileOutPrice: "ارزش به قیمت امانی",
  discountOf: (p: string) => `تخفیف پیش‌فرض ${toPersianDigits(p)}٪`,
  actionSale: "ثبت فروش امانی",
  actionReturn: "برگشت به انبار",
  actionPayment: "ثبت پرداخت",
  actionHandover: "تحویل امانی",
  tabOut: "کالای نزد او",
  tabSales: "فروش‌ها",
  tabPayments: "پرداخت‌ها",
  tabReturns: "برگشت‌ها",
  tabHandovers: "تحویل‌ها",
  noOut: "الان کالایی نزد او نیست.",
  noSales: "هنوز فروشی ثبت نشده.",
  noPayments: "هنوز پرداختی ثبت نشده.",
  noReturns: "هنوز برگشتی ثبت نشده.",
  noHandovers: "هنوز تحویلی ثبت نشده.",
  outOf: (out: number, units: number) => `${formatNumber(out)} از ${formatNumber(units)} عدد نزد او`,
  soldReturned: (sold: number, returned: number) => `فروخته ${formatNumber(sold)} · برگشته ${formatNumber(returned)}`,
  unitPriceLabel: "قیمت امانی",
  unitCostLabel: "بها",
  handoverOn: (num: string, day: string) => `${num} · ${day}`,
  salesTotal: "جمع فروش",
  paidLabel: "پرداخت‌شده",
  outstandingLabel: "مانده",
  voidedSale: "برگردانده‌شده",
  openSale: "باز کردن فروش",
  openHandover: "باز کردن تحویل",
  returnedUnits: (n: number) => `${formatNumber(n)} عدد`,
  paymentOn: (day: string) => `پرداخت ${day}`,
  paysSales: (names: string) => `برای ${names}`,
  editPayment: "ویرایش پرداخت",
  deletePayment: "حذف پرداخت",
  ownerNote: "فقط شما این صفحه را می‌بینید؛ بها و سود روی فاکتور مشتری نمی‌آید.",

  // ---- payment status
  status: { UNPAID: "پرداخت‌نشده", PARTIAL: "پرداخت بخشی", PAID: "پرداخت‌شده" } as Record<PaymentStatus, string>,

  // ---- the quantity picker of the sale and return dialogs
  qty: "تعداد",
  all: "همه",
  nothing: "هیچ",
  pickLines: "تعداد هر کالا را وارد کنید.",
  noLinesChosen: "حداقل یک کالا را انتخاب کنید.",
  saleTitle: "ثبت فروش امانی",
  saleHelp: "کالایی که امانت‌دار فروخته را مشخص کنید. درآمد و بهای تمام‌شده همین حالا در گزارش‌ها ثبت می‌شود و او همین مبلغ را بدهکار می‌شود. موجودی انبار تغییر نمی‌کند.",
  saleDay: "روز فروش",
  saleNotes: "یادداشت",
  saleSave: "ثبت فروش",
  saleRevenue: "درآمد",
  saleCogs: "بهای تمام‌شده",
  saleProfit: "سود",
  salePreviewNote: "پیش‌نمایش؛ مبلغ نهایی را سرور ثبت می‌کند.",
  saleToast: (inv: string) => `فروش امانی ${inv} ثبت شد`,
  returnTitle: "برگشت به انبار",
  returnHelp: "کالای فروش‌نرفته که پس آمده را مشخص کنید. به انبار برمی‌گردد (با همان بهای تحویل) و روی سود و زیان اثری ندارد.",
  returnDay: "روز برگشت",
  returnNotes: "یادداشت",
  returnSave: "برگشت به انبار",
  returnStock: (before: number, after: number) => `موجودی انبار ${formatNumber(before)} ← ${formatNumber(after)}`,
  returnToast: "برگشت به انبار ثبت شد",
  previewLoading: "در حال بررسی…",

  // ---- the payment dialogs
  payTitle: "ثبت پرداخت",
  payHelp: "پولی که امانت‌دار داده است. از قدیمی‌ترین فروش کم می‌شود. پرداخت سود و زیان نیست و تسویه هم نیست.",
  payOwed: "بدهی امانی",
  payAmount: "مبلغ",
  payDate: "روز پرداخت",
  payMethod: "روش پرداخت",
  payReference: "شماره پیگیری",
  payNote: "یادداشت",
  paySplit: "تقسیم میان فروش‌ها (قدیمی‌ترین اول)",
  paySplitOwes: (m: string) => `مانده ${m}`,
  paySplitLoading: "در حال محاسبه تقسیم…",
  paySave: "ثبت پرداخت",
  payAmountRequired: "مبلغ پرداخت را وارد کنید.",
  payToast: "پرداخت ثبت شد",
  payEditTitle: "ویرایش پرداخت",
  payEditHelp: "فقط روز، روش، شماره پیگیری و یادداشت قابل ویرایش است. برای تغییر مبلغ، پرداخت را حذف و دوباره ثبت کنید.",
  payEditToast: "پرداخت ویرایش شد",
  payDeleteTitle: "حذف پرداخت؟",
  payDeleteConfirm: "حذف پرداخت",
  payDeleteLine: (amount: string, day: string) => `پرداخت ${amount} در ${day} حذف می‌شود و امانت‌دار دوباره آن را بدهکار است.`,
  payDeleteToast: "پرداخت حذف شد",

  // ---- the new hand-over
  formTitle: "تحویل امانی",
  formHelp: "کالایی که به امانت‌دار می‌دهید. از انبار کم می‌شود، اما تا فروش ثبت نشود روی سود و زیان اثری ندارد. قیمت و بهای هر کالا همین امروز ثابت می‌شود.",
  formConsignee: "امانت‌دار",
  formConsigneePh: "انتخاب امانت‌دار",
  formConsigneeSearch: "جستجوی امانت‌دار",
  formNoConsignee: "امانت‌دار فعالی نیست",
  formNoMatch: (q: string) => `امانت‌داری با «${q}» پیدا نشد.`,
  formDay: "روز تحویل",
  formDiscount: "تخفیف این تحویل (درصد)",
  formDiscountHelp: "قیمت امانی هر کالا از قیمت فروش و این درصد ساخته می‌شود؛ قیمت هر ردیف را می‌توانید جدا تغییر دهید.",
  formNotes: "یادداشت",
  formProducts: "کالاها",
  formAddProduct: "افزودن کالا",
  formProductSearch: "جستجوی کالا",
  formProductPh: "انتخاب کالا",
  formNoProducts: "کالایی پیدا نشد",
  formProductNoMatch: (q: string) => `کالایی با «${q}» پیدا نشد.`,
  formStock: (n: number) => `${formatNumber(n)} عدد در انبار`,
  formMadeToOrder: "ساخت هنگام تحویل",
  formMadeToOrderNote: (from: number, make: number) =>
    make > 0 ? `${formatNumber(from)} عدد از موجودی، ${formatNumber(make)} عدد از دستور ساخت با متریال امروز` : `${formatNumber(from)} عدد از موجودی`,
  formRetail: "قیمت فروش",
  formPrice: "قیمت امانی",
  formCost: "بها",
  formQty: "تعداد",
  formRemove: "حذف ردیف",
  formTotal: "جمع به قیمت امانی",
  formTotalCost: "جمع به بها",
  formMaterials: "متریال برای ساخت",
  formMaterialLine: (name: string, qty: string, unit: string) => `${name}: ${qty} ${unit}`,
  formPreviewNote: "پیش‌نمایش از سرور؛ ثبت نهایی همین اعداد را می‌نویسد.",
  formSave: "ثبت تحویل",
  formNoLines: "حداقل یک کالا اضافه کنید.",
  formBlocked: "این تحویل را نمی‌شود ثبت کرد",
  formToast: (num: string) => `تحویل ${num} ثبت شد`,
  priceInvalid: "قیمت را به‌صورت عدد دقیق وارد کنید.",

  // ---- the hand-over page
  hoNotFoundTitle: "این تحویل پیدا نشد",
  hoCancelled: "این تحویل باطل شده است",
  hoCancelledBody: (reason: string) => `دلیل: ${reason}`,
  hoDiscount: (p: string) => `تخفیف ${toPersianDigits(p)}٪`,
  hoPrint: "چاپ رسید تحویل", // NEW
  hoEdit: "ویرایش تحویل",
  hoCancel: "باطل‌کردن تحویل",
  hoUnits: "تعداد کل",
  hoOut: "الان نزد او",
  hoTotalPrice: "جمع به قیمت امانی",
  hoTotalCost: "جمع به بها",
  hoMade: (n: number) => `${formatNumber(n)} عدد ساخته شده`,
  hoLines: "کالاهای این تحویل",
  hoReturns: "برگشت‌های این تحویل",
  hoEditTitle: "ویرایش تحویل",
  hoEditHelp: "روز، یادداشت و قیمت امانی ردیف‌ها قابل ویرایش است. موجودی و سود و زیان تغییر نمی‌کند.",
  hoEditToast: "تحویل ویرایش شد",
  hoCancelTitle: "باطل‌کردن تحویل؟",
  hoCancelHelp: "همه کالاهای این تحویل (و متریالی که برای ساختش رفته) با همان بهای روز تحویل به انبار برمی‌گردد.",
  hoCancelReason: "دلیل",
  hoCancelReasonRequired: "دلیل باطل‌کردن را بنویسید.",
  hoCancelPuts: "به انبار برمی‌گردد",
  hoCancelConfirm: "باطل‌کردن تحویل",
  hoCancelToast: "تحویل باطل شد",

  // ---- a consignment sale in the orders screens
  saleOrder: "فروش امانی",
  saleOfConsignee: (name: string) => `فروش امانی به ${name}`,
  consigneeLink: "صفحه امانت‌دار",
  undoSale: "برگرداندن فروش",
  undoTitle: "برگرداندن این فروش؟",
  undoHelp: "فروش از درآمد و سود و زیان بیرون می‌رود و کالا دوباره جزو کالای نزد امانت‌دار حساب می‌شود. موجودی انبار تغییر نمی‌کند.",
  undoReason: "دلیل",
  undoReasonRequired: "دلیل را بنویسید.",
  undoConfirm: "برگرداندن فروش",
  undoToast: "فروش برگردانده شد",
  undoBlockedPayments: (paid: string) => `برای این فروش ${paid} پرداخت ثبت شده است. اول آن پرداخت‌ها را از صفحه امانت‌دار حذف کنید.`,
  lockedNote: "فروش امانی تغییر وضعیت، ویرایش مبلغ، لغو یا مرجوعی ندارد؛ فقط می‌توان آن را برگرداند.",
  discountLabel: "تخفیف امانی",
  itemCost: "بها",
  itemProfit: "سود",
  orderPaid: "پرداخت‌شده",
  orderOutstanding: "مانده",
  orderStatusLabel: "وضعیت پرداخت",
  total: "جمع",
  cogs: "بهای تمام‌شده",

  // ---- the dashboard card
  cardTitle: "امانی",
  cardOwed: "بدهی امانی",
  cardOut: "کالای نزد امانت‌داران (به بها)",
  cardOutPrice: "به قیمت امانی",
  cardOwing: (n: number) => `${formatNumber(n)} امانت‌دار بدهکار`,
  cardAll: "همه امانت‌داران",
  cardEmpty: "کالایی به امانت نداده‌اید.",
  cardNote: "امانی در سود و زیان نیست تا فروش ثبت شود؛ پرداخت‌ها پول دریافتی است، نه درآمد و نه تسویه.",
  cardError: "بارگذاری امانی ممکن نشد",

  // ---- the reports
  noMethodNote: "ردیف «بدون روش» فروش‌های امانی را هم دارد: فروش امانی روش پرداخت ندارد و هیچ‌وقت در انتظار تسویه نیست.",
} as const

/** The Persian text of a refusal (a write's error or a preview blocker), by kind. */
export function errorText(c: ConsignmentErrorKind): string {
  switch (c.kind) {
    case "consignee_inactive":
      return "این امانت‌دار غیرفعال است و تحویل جدید نمی‌گیرد."
    case "duplicate_item":
      return "یک کالا فقط یک‌بار در هر تحویل یا فهرست می‌آید."
    case "line_mismatch":
      return "این ردیف مال تحویل فعال همین امانت‌دار نیست."
    case "exceeds_out":
      return c.out != null && c.productName
        ? `از «${c.productName}» فقط ${formatNumber(c.out)} عدد نزد امانت‌دار مانده است.`
        : "تعداد از کالای نزد امانت‌دار بیشتر است."
    case "date_before_handover":
      return c.handoverDate ? `روز انتخابی پیش از روز تحویل (${toPersianDigits(c.handoverDate.replace(/-/g, "/"))}) است.` : "روز انتخابی پیش از روز تحویل است."
    case "has_activity":
      return "این تحویل برگشت یا فروش دارد؛ باطل‌کردن یا انتقال روز و قیمت ردیف فروخته‌شده ممکن نیست."
    case "already_cancelled":
      return "این تحویل پیش‌تر باطل شده است."
    case "stocktake_after":
      return c.itemName
        ? `بعد از این تحویل «${c.itemName}» شمارش شده است؛ برگرداندنش به انبار آن را دوبار می‌شمارد.`
        : "بعد از این تحویل یکی از کالاها شمارش شده است."
    case "order_locked":
      return "فروش امانی فقط یادداشتش قابل ویرایش است."
    case "sale_has_payments":
      return c.paid != null
        ? `برای این فروش ${formatMoney(c.paid)} پرداخت ثبت شده است. اول آن پرداخت‌ها را حذف کنید.`
        : "برای این فروش پرداخت ثبت شده است. اول آن پرداخت‌ها را حذف کنید."
    case "payment_exceeds_balance":
      return c.balance != null ? `مبلغ از کل بدهی امانی (${formatMoney(c.balance)}) بیشتر است.` : "مبلغ از کل بدهی امانی بیشتر است."
    case "payment_exceeds_due":
      return c.due != null ? `مبلغ از مانده آن فروش (${formatMoney(c.due)}) بیشتر است.` : "مبلغ از مانده آن فروش بیشتر است."
    case "payment_allocation_mismatch":
      return "جمع تقسیم‌ها با مبلغ پرداخت برابر نیست."
    case "payment_order_mismatch":
      return "این فروش، فروش بازِ همین امانت‌دار نیست."
    case "payment_before_sale":
      return c.saleDate ? `روز پرداخت پیش از روز فروش (${toPersianDigits(c.saleDate.replace(/-/g, "/"))}) است.` : "روز پرداخت پیش از روز فروش است."
    case "period_closed":
      return "این روز در دورهٔ بسته‌شده است؛ فروش یا برگرداندن فروش در آن ممکن نیست."
    case "date_in_future":
      return "روز نمی‌تواند در آینده باشد."
    case "amount_too_large":
      return "مبلغ از بیشینه مجاز بزرگ‌تر است."
    case "insufficient_stock":
      return c.itemName ? `موجودی «${c.itemName}» کافی نیست.` : "موجودی کافی نیست."
    case "product_inactive":
      return c.productName ? `«${c.productName}» بایگانی شده است.` : "یکی از کالاها بایگانی شده است."
    case "product_no_unit_cost":
      return c.productName ? `«${c.productName}» بها ندارد؛ اول بهایش را ثبت کنید.` : "یکی از کالاها بها ندارد."
    case "product_no_recipe":
      return c.productName ? `«${c.productName}» ساخت هنگام فروش است اما دستور ساخت ندارد.` : "یکی از کالاها دستور ساخت ندارد."
    case "not_found":
      return "پیدا نشد؛ شاید پاک شده باشد."
    default:
      return ""
  }
}
