/**
 * Every Persian string on the record-sale screen, verbatim from
 * design/screens/02-record-sale.md §2 (plus the few strings agreed for the
 * made-to-order rule). Amounts and counts are interpolated from live data —
 * never the design's sample numbers.
 */

import { Boxes, Camera, Ellipsis, Globe, Handshake, Store, type LucideIcon } from "lucide-react"
import { currencyLabel, formatMoney } from "@/lib/money"
import { formatNumber, toPersianDigits } from "@/lib/persian-numbers"

export const CHANNEL_IDS = [
  "WEBSITE",
  "INSTAGRAM",
  "WHOLESALE",
  "IN_PERSON",
  "OTHER",
] as const
export type Channel = (typeof CHANNEL_IDS)[number]

export const STATUS_IDS = ["DRAFT", "PENDING", "PAID", "COMPLETED"] as const
export type SaleStatus = (typeof STATUS_IDS)[number]

type ChannelMeta = {
  name: string
  icon: LucideIcon
  /** Tailwind classes; literal so the JIT sees them. */
  text: string
  square: string
  /** Line 2 of the tile when the channel applies no shipping charge. */
  noShipTile: string
  /** Shipping help when the channel applies no shipping charge. */
  noShipHelp: string
}

export const CHANNELS: Record<Channel, ChannelMeta> = {
  WEBSITE: {
    name: "وب‌سایت",
    icon: Globe,
    text: "text-ch-web",
    square: "bg-ch-web",
    noShipTile: "بدون هزینه ارسال",
    noShipHelp: "در صورت نیاز مبلغ را وارد کنید.",
  },
  INSTAGRAM: {
    name: "اینستاگرام",
    icon: Camera,
    text: "text-ch-insta",
    square: "bg-ch-insta",
    noShipTile: "بدون هزینه ارسال",
    noShipHelp: "در صورت نیاز مبلغ را وارد کنید.",
  },
  WHOLESALE: {
    name: "عمده‌فروشی",
    icon: Boxes,
    text: "text-ch-wholesale",
    square: "bg-ch-wholesale",
    noShipTile: "بدون هزینه ارسال",
    noShipHelp:
      "عمده‌فروشی هزینه ارسال از مشتری نمی‌گیرد؛ هزینه پست جداگانه ثبت می‌شود.",
  },
  IN_PERSON: {
    name: "حضوری",
    icon: Store,
    text: "text-ch-inperson",
    square: "bg-ch-inperson",
    noShipTile: "بدون ارسال",
    noShipHelp: "فروش حضوری ارسال ندارد.",
  },
  OTHER: {
    name: "سایر",
    icon: Ellipsis,
    text: "text-ch-other",
    square: "bg-ch-other",
    noShipTile: "مقادیر دستی",
    noShipHelp: "در صورت نیاز مبلغ را وارد کنید.",
  },
}

/**
 * NEW: the channel of a consignment sale («امانی», accounting-rules section 24). It is NOT in `CHANNEL_IDS`: no sale form,
 * channel setting or postage rule offers it. Orders screens, filters and reports name it through `channelMeta`.
 */
export const CONSIGNMENT_CHANNEL = "CONSIGNMENT"
export const CONSIGNMENT_META: ChannelMeta = {
  name: "امانی",
  icon: Handshake,
  text: "text-ch-consignment",
  square: "bg-ch-consignment",
  noShipTile: "",
  noShipHelp: "",
}

/** The channels an order can be filtered by: the five of the sale form, and consignment sales. */
export const ORDER_CHANNEL_IDS = [...CHANNEL_IDS, CONSIGNMENT_CHANNEL] as const

/** The label data of any order channel (a code the app does not know gives undefined). */
export function channelMeta(channel: string): ChannelMeta | undefined {
  return channel === CONSIGNMENT_CHANNEL ? CONSIGNMENT_META : (CHANNELS as Record<string, ChannelMeta>)[channel]
}

/** The Persian name of any order channel, or the code itself when unknown. */
export function channelName(channel: string): string {
  return channelMeta(channel)?.name ?? channel
}

export const STATUSES: Record<SaleStatus, { name: string; help: string; badge: string }> = {
  DRAFT: {
    name: "پیش‌نویس",
    help: "فقط ذخیره می‌شود؛ بعداً می‌توانید آن را به «در انتظار»، «پرداخت‌شده» یا «تکمیل‌شده» تغییر دهید.",
    badge: "border border-dashed border-border-strong bg-card text-text-2",
  },
  PENDING: {
    name: "در انتظار",
    help: "کالا و بسته‌بندی کسر می‌شود؛ پس از دریافت وجه، وضعیت را «پرداخت‌شده» کنید.",
    badge: "bg-warn-soft text-warn",
  },
  PAID: {
    name: "پرداخت‌شده",
    help: "وجه دریافت شده ولی سفارش هنوز ارسال یا تحویل نشده است.",
    badge: "bg-info-soft text-info",
  },
  COMPLETED: {
    name: "تکمیل‌شده",
    help: "وجه دریافت و سفارش ارسال یا تحویل شده است.",
    badge: "bg-profit-soft text-profit",
  },
}

const fa = toPersianDigits

export const T = {
  // channel card
  channelCard: "کانال فروش و مشتری",
  channelCardCaption: "پیش‌فرض‌ها بر اساس کانال پر می‌شوند",
  channelLabel: "کانال فروش",
  channelHelp:
    "تغییر کانال، هزینه ارسال و بسته‌بندی را به پیش‌فرض همان کانال برمی‌گرداند و هزینه پست را روشن یا خاموش می‌کند و قیمت‌ها را خرده یا عمده می‌کند؛ قیمت‌هایی که دستی ویرایش کرده‌اید دست نمی‌خورند.",
  tileShip: (amount: number) => `ارسال ${formatMoney(amount)}`,
  tilePostOn: "با هزینه پست",
  tilePostOff: "بدون پست",
  customerLabel: "نام مشتری",
  optional: "(اختیاری)",
  customerPlaceholder: "مثلاً: خریدار اینستاگرام",
  customerHelp: "روی فاکتور چاپ می‌شود.",

  // items card
  itemsCard: "اقلام سفارش",
  rowCount: (n: number) => `${fa(n)} ردیف`,
  colProduct: "محصول",
  colQty: "تعداد",
  get colUnitPrice() {
    return `قیمت واحد (${currencyLabel()})`
  },
  colRowTotal: "جمع ردیف",
  pickProduct: "انتخاب محصول…",
  pickProductHelp: "جستجو با نام یا دسته",
  outOfStock: "ناموجود",
  stockPill: (n: number) => `موجودی ${formatNumber(n)}`,
  priceRetail: "قیمت خرده",
  priceWholesale: "قیمت عمده",
  priceManual: (def: number) => `دستی · پیش‌فرض ${formatMoney(def)}`,
  addDiscount: "افزودن تخفیف",
  discountAmount: "مبلغ تخفیف",
  orderDiscount: "تخفیف کل فاکتور", // NEW
  addOrderDiscount: "افزودن تخفیف کل فاکتور", // NEW
  discountPercent: "درصد تخفیف", // NEW
  percentPlaceholder: "مثلاً ۱۰", // NEW
  maxDiscount: (max: number) => `حداکثر تخفیف: ${formatMoney(max)}`, // NEW
  maxPercent: "حداکثر تخفیف: ۱۰۰٪", // NEW
  percentAmount: "مبلغ تخفیف:", // NEW
  vPercent: "درصد باید عددی از ۰ تا ۱۰۰ با حداکثر دو رقم اعشار باشد.", // NEW
  vOrderDiscount: (discount: number, items: number) =>
    `تخفیف کل فاکتور (${formatMoney(discount)}) از جمع اقلام پس از تخفیف (${formatMoney(items)}) بیشتر است.`, // NEW
  removeDiscount: "حذف تخفیف",
  addRow: "افزودن ردیف",
  addProductMobile: "افزودن محصول",
  itemsNetFooter: "جمع اقلام پس از تخفیف:",
  rowTotalMobile: "جمع:",
  get unit() {
    return currencyLabel()
  },
  increase: "افزایش",
  decrease: "کاهش",
  removeRow: "حذف ردیف",
  unitPriceAria: "قیمت واحد",

  // made-to-order (agreed additions)
  madeToOrder: "ساخت هنگام فروش",
  recipeChecking: "در حال بررسی دستور تولید…",
  estimatedCost: (n: number) => `بهای تخمینی ${formatMoney(n)}`,
  // NEW: a recipe material has cost 0 ("not entered"). A warning only: the sale is still saved.
  recipeIncompleteMeta: "بهای تخمینی ناقص",
  recipeIncomplete: (name: string, materials: string[]) =>
    `بهای «${name}» ناقص است: بهای ${materials.map((m) => `‹${m}›`).join("، ")} ثبت نشده. فروش ثبت می‌شود، ولی بهای تمام‌شدهٔ آن کمتر از واقعیت ذخیره می‌شود.`,

  // picker
  pickerSearchPlaceholder: "جستجوی نام یا دسته…",
  pickerSearchAria: "جستجوی محصول",
  pickerListAria: "فهرست محصولات",
  pickerPriceCol: (wholesale: boolean) => (wholesale ? "قیمت عمده" : "قیمت خرده"),
  pickerStockCol: "موجودی",
  pickerNoCost: "بهای تمام‌شده ثبت نشده",
  pickerStockUnits: (n: number) => `${formatNumber(n)} عدد`,
  pickerNoResult: (q: string) => `محصولی با «${q}» پیدا نشد.`,

  // shipping & packaging
  shippingCard: "ارسال و بسته‌بندی",
  shippingLabel: "هزینه ارسال دریافتی از مشتری",
  shippingLabelMobile: "هزینه ارسال دریافتی",
  shippingDefaultHelp: (channelName: string) => `پیش‌فرض ${channelName}؛ قابل ویرایش است.`,
  shippingOverride: (channelName: string, def: number) =>
    `مقدار دستی — پیش‌فرض «${channelName}» ${formatMoney(def)} است.`,
  shippingOverrideMobile: (def: number) => `مقدار دستی — پیش‌فرض ${formatMoney(def)} ·`,
  restore: "بازگردانی",
  kitLabel: "کیت بسته‌بندی",
  internalChip: "هزینه داخلی",
  kitCost: (n: number) => (n ? formatMoney(n) : "بدون هزینه"),
  noKit: "بدون بسته‌بندی",
  noKitDesc: "تحویل دستی",
  defaultTag: "پیش‌فرض",
  kitHelp: "با ثبت فروش، یک عدد از این کیت از موجودی بسته‌بندی کم می‌شود.",

  // internal costs
  internalCard: "هزینه‌های داخلی",
  internalCardCaption: "به مشتری نمایش داده نمی‌شود",
  get internalMobileNote() {
    return `مبالغ به ${currencyLabel()} · به مشتری نمایش داده نمی‌شود.`
  },
  postageLabel: "هزینه پست (تخمینی)",
  postageLabelMobile: "پست (تخمینی)",
  postageOn: "روشن برای این کانال",
  postageOff: "خاموش برای این کانال",
  postageHelpOn: (window: number) =>
    `جمع پرداختی ÷ جمع سفارش‌ها در ${fa(window)} پرداخت اخیر به پست · یک تخمین برای کل فروشگاه؛ مبلغ واقعی را پس از ارسال در سفارش ثبت کنید.`,
  postageHelpOff: (channelName: string) => `«${channelName}» ارسال پستی ندارد؛ هزینه پست صفر است.`,
  postageHint: (window: number) => `جمع پرداختی ÷ جمع سفارش‌ها در ${fa(window)} پرداخت اخیر`,
  postageHintShort: "جمع پرداختی ÷ جمع سفارش‌ها",
  feeLabel: "کارمزد تراکنش",
  methodLabel: "روش پرداخت", // NEW
  methodAria: "روش پرداخت سفارش", // NEW
  methodNone: "بدون روش", // NEW (only as the label of an old order that has no method; a new sale can't pick it)
  methodPlaceholder: "انتخاب روش پرداخت", // NEW
  methodRequired: "برای ثبت فروش، یک روش پرداخت انتخاب کنید.", // NEW
  methodDefaultInactive: (name: string) => `${name} (پیش‌فرض کانال، غیرفعال)`, // NEW
  methodsFailed: "فهرست روش‌های پرداخت بارگذاری نشد.", // NEW
  methodsRetry: "تلاش دوباره", // NEW
  noMethods: "هنوز روش پرداختی تعریف نشده. بدون روش پرداخت فروش ثبت نمی‌شود؛ ابتدا یک روش پرداخت بسازید.", // NEW
  noMethodsLink: "تعریف روش پرداخت در تنظیمات", // NEW
  feeAuto: "کارمزد درگاه (خودکار)", // NEW
  feeManual: "کارمزد درگاه (دستی)", // NEW
  feeEdit: "ویرایش دستی", // NEW
  feeBackAuto: "بازگشت به خودکار", // NEW
  feeComputing: "در حال محاسبه…", // NEW
  feeFailed: "کارمزد محاسبه نشد.", // NEW
  feeInvalid: "کارمزد واردشده معتبر نیست.", // NEW
  feeAutoHelp: "سرور با کارمزد این روش، روی مبلغ قابل پرداخت حساب می‌کند و همان روی سفارش ثبت می‌شود.", // NEW
  feeManualHelp: "این مبلغ به‌جای کارمزد خودکار روی سفارش ثبت می‌شود.", // NEW
  referenceLabel: "شماره پیگیری / رسید", // NEW
  referencePlaceholder: "مثلاً شماره پیگیری تراکنش", // NEW
  paidDateLabel: "تاریخ پرداخت", // NEW
  paidDateHelp: "روزی که مشتری پول را پرداخت کرد؛ تاریخ آینده مجاز نیست.", // NEW
  today: "امروز", // NEW
  orderDateLabel: "تاریخ فروش", // NEW
  orderDateFuture: "تاریخ فروش نمی‌تواند در آینده باشد.", // NEW
  orderDateBackdatedHint: "بهای تمام‌شده و موجودی بر اساس امروز ثبت می‌شود", // NEW
  staleTitle: "تاریخ فروش بیش از ۳۱ روز قبل است", // NEW
  staleBody: (date: string) => `این تاریخ بیش از ۳۱ روز قبل است؛ مطمئنی؟ (${date})`, // NEW
  staleConfirm: "بله، ثبت کن", // NEW
  staleBack: "بازگشت به فرم", // NEW
  successMethod: (name: string) => `روش پرداخت: ${name}`, // NEW
  successFee: (fee: string) => `کارمزد ثبت‌شده: ${fee}`, // NEW
  successRef: (ref: string) => `پیگیری: ${ref}`, // NEW
  feeHelp: "کارمزد درگاه پرداخت یا کارت‌خوان، اگر دارد.",

  // status
  statusCard: "وضعیت سفارش",
  statusAria: "وضعیت",
  draftNoteBold: "پیش‌نویس موجودی را رزرو نمی‌کند",
  draftNoteRest:
    " و در گزارش فروش و سود حساب نمی‌شود؛ سایر وضعیت‌ها کالا و بسته‌بندی را همان لحظه از موجودی کم می‌کنند.",
  draftNoteRestMobile: "؛ سایر وضعیت‌ها کالا و بسته‌بندی را همان لحظه از موجودی کم می‌کنند.",

  // summary
  summaryAria: "خلاصه سفارش",
  customerPart: "پرداختی مشتری",
  itemsGross: (qty: number) => `جمع اقلام (${formatNumber(qty)} عدد)`,
  discount: "تخفیف ردیف‌ها", // NEW
  orderDiscountRow: (percent: string | null) => (percent ? `تخفیف کل فاکتور (${percent}٪)` : "تخفیف کل فاکتور"), // NEW
  shipping: "هزینه ارسال",
  manualChip: "دستی",
  payable: "مبلغ قابل پرداخت",
  internalPart: "داخلی",
  internalPartCaption: "هرگز به مشتری نمایش داده نمی‌شود",
  internalPartMobile: "داخلی — به مشتری نمایش داده نمی‌شود",
  cogs: "بهای تمام‌شده کالا",
  packaging: (kitName: string) => `بسته‌بندی · ${kitName}`,
  postageRow: "پست (تخمینی)",
  fee: "کارمزد تراکنش",
  profit: "سود این سفارش",
  loss: "زیان این سفارش",
  unknown: "نامشخص",
  margin: "حاشیه سود",
  shipEcon: "ارسال این سفارش: دریافتی",
  shipEconCost: "− هزینه",
  saveSale: "ثبت فروش",
  // ── «ویرایش سفارش» (the same form, in place; the invoice number stays) ──
  editTitle: "ویرایش سفارش", // NEW
  editBody: "شمارهٔ فاکتور همین می‌ماند. تاریخ، پرداخت، اقلام (محصول، تعداد، قیمت و تخفیف)، تخفیف کل فاکتور، هزینهٔ ارسال، بسته‌بندی، پست، مشتری و یادداشت را تغییر دهید؛ پیش از ذخیره، اثر هر تغییر را روی موجودی و حساب‌ها می‌بینید.", // NEW
  editLinesClosed: "اقلام این سفارش در این وضعیت دیگر تغییر نمی‌کنند.", // NEW
  editStockWarn: (name: string, stock: number) => `موجودی «${name}» ${formatNumber(stock)} عدد است؛ برای افزودن این تعداد کافی نیست (بررسی نهایی با سرور است).`, // NEW
  editDuplicate: (name: string) => `«${name}» در دو ردیف آمده؛ هر محصول یک ردیف دارد.`, // NEW
  editDuplicateInline: "این محصول ردیف دیگری هم دارد.", // NEW
  editCostLater: "پس از بررسی تغییرات", // NEW
  editChannelLocked: (channel: string) => `کانال فروش: ${channel} (در ویرایش تغییر نمی‌کند)`, // NEW
  editStatusLocked: (status: string) => `وضعیت: ${status} (از صفحهٔ سفارش تغییر می‌کند)`, // NEW
  editPostageLabel: "هزینهٔ پست (هزینهٔ فروشگاه)", // NEW
  editPostageHelp: "فقط سود این سفارش تغییر می‌کند؛ روی فاکتور نمی‌آید.", // NEW
  editNotesLabel: "یادداشت", // NEW
  editReview: "بررسی تغییرات", // NEW
  editNoChange: "هنوز چیزی تغییر نکرده است.", // NEW
  editLoadFailed: "سفارشی که باید ویرایش شود خوانده نشد.", // NEW
  editBackToOrder: "بازگشت به سفارش", // NEW
  editBlockedTitle: "این سفارش را نمی‌توان ویرایش کرد", // NEW
  editVoided: "این سفارش باطل شده و دیگر ویرایش نمی‌شود.", // NEW
  saveDraft: "ذخیره پیش‌نویس",
  saving: "در حال ثبت…",
  cancel: "انصراف",
  quickSave: "ثبت سریع",
  profitShort: "سود",
  showSummary: "نمایش خلاصه کامل",
  close: "بستن",

  // validation
  errorCount: (n: number) => `${fa(n)} مورد مانع ثبت است`,
  v1: (row: number) => `برای ردیف ${fa(row)} محصول انتخاب نشده است.`,
  v2Blocking: (available: string, name: string) =>
    `موجودی کافی نیست — فقط ${available} «${name}» موجود است.`,
  v2BlockingZero: (name: string) =>
    `«${name}» ناموجود است؛ برای ثبت با این وضعیت ابتدا موجودی را افزایش دهید.`,
  v2UseMax: (n: number) => `تعداد را ${formatNumber(n)} کن`,
  v2Summary: (name: string) => `تعداد «${name}» از موجودی بیشتر است.`,
  v2Draft: (name: string, stock: number) =>
    `پیش‌نویس موجودی را رزرو نمی‌کند — موجودی فعلی «${name}»: ${
      stock === 0 ? "ناموجود" : `${formatNumber(stock)} عدد`
    }. پیش از تغییر وضعیت، موجودی را بررسی کنید.`,
  saveAsDraft: "ذخیره به‌عنوان پیش‌نویس",
  v3BannerTitle: (name: string) => `«${name}» بهای تمام‌شده ندارد — ثبت با این وضعیت ممکن نیست`,
  v3BannerBody:
    "تا بهای تمام‌شده این محصول مشخص نشود، سود این سفارش قابل محاسبه نیست. ابتدا در «محصولات و متریال» بهای تمام‌شده را وارد کنید (یا از تولید/خرید محاسبه شود)، سپس به همین فرم برگردید؛ اطلاعات فرم حفظ می‌شود. اگر عجله دارید، فعلاً به‌صورت پیش‌نویس ذخیره کنید.",
  v3SetCost: "ثبت بهای تمام‌شده",
  v3Inline:
    "بهای تمام‌شده این محصول ثبت نشده است؛ ثبت با وضعیت‌های در انتظار، پرداخت‌شده و تکمیل‌شده مسدود است.",
  v3Summary: (name: string) => `«${name}» بهای تمام‌شده ندارد.`,
  v3DraftTitle: (name: string) => `«${name}» بهای تمام‌شده ندارد — سود این سفارش نامشخص می‌ماند`,
  v3DraftBody:
    "پیش‌نویس ذخیره می‌شود، ولی تا ثبت بهای تمام‌شده نمی‌توان سود را حساب کرد و وضعیت را از «پیش‌نویس» تغییر داد.",
  v3DraftInline:
    "بهای تمام‌شده این محصول ثبت نشده است؛ در پیش‌نویس اشکالی ندارد، فقط سود «نامشخص» می‌ماند.",
  noRecipe: (name: string) => `«${name}» دستور تولید ندارد — ثبت با این وضعیت ممکن نیست`,
  noRecipeSummary: (name: string) => `«${name}» دستور تولید ندارد.`,
  noRecipeDraft: (name: string) =>
    `پیش‌نویس ذخیره می‌شود، ولی «${name}» دستور تولید ندارد؛ پیش از تغییر وضعیت آن را تعریف کنید.`,
  v4: (discount: number, gross: number) =>
    `تخفیف (${formatMoney(discount)}) از جمع این ردیف (${formatMoney(gross)}) بیشتر است. حداکثر تخفیف ${formatMoney(gross)} است.`,
  v4Summary: (name: string) => `تخفیف «${name}» از جمع ردیف بیشتر است.`,
  v5: "حداقل یک قلم به سفارش اضافه کنید.",
  vMoney: "مبلغی که وارد شده دقیق نیست؛ آن را اصلاح کنید.", // NEW (MoneyInput null: no exact amount; the field says why)
  vMethodInactive: (name: string) => `روش پرداخت «${name}» غیرفعال است؛ روش پرداخت دیگری انتخاب کنید.`, // NEW
  vMethodRequired: "روش پرداخت انتخاب نشده است.", // NEW
  vNoMethods: "روش پرداختی تعریف نشده؛ ابتدا در تنظیمات یک روش پرداخت بسازید.", // NEW
  vMethodUnavailable: "فهرست روش‌های پرداخت بارگذاری نشد و این کانال روش پیش‌فرض دارد؛ دوباره تلاش کنید.", // NEW
  v6: "تعداد باید حداقل ۱ باشد.",

  // orders waiting for materials (accounting-rules section 25)
  shortTitle: "کمبود موجودی", // NEW
  shortLead:
    "برای این فروش موجودی کافی نیست. می‌توانید آن را «در انتظار متریال» ثبت کنید: فروش و پرداخت ثبت می‌شود، اما موجودی همین حالا کم نمی‌شود و تا «ساخت و ارسال» در هیچ گزارشی حساب نمی‌شود.", // NEW
  shortRow: (name: string, needed: string, available: string, missing: string, unit: string) =>
    `«${name}»: لازم ${needed} ${unit}، موجود ${available}، کمبود ${missing}`, // NEW
  shortSource: { LINE: "کالا", RECIPE: "دستور ساخت", KIT: "بسته‌بندی" } as Record<string, string>, // NEW
  shortSpoken: (qty: string, unit: string) => `سفارش‌های در انتظار متریال هم ${qty} ${unit} از آن لازم دارند.`, // NEW
  shortNoCost: (name: string) => `بهای «${name}» ثبت نشده؛ تا بها وارد نشود «ساخت و ارسال» انجام نمی‌شود.`, // NEW
  shortPostage: "هزینهٔ پست هنگام «ساخت و ارسال» با برآورد همان روز ثبت می‌شود.", // NEW
  shortCompleted: "وضعیت «تکمیل‌شده» به‌صورت «پرداخت‌شده» ثبت می‌شود، چون کالا هنوز ارسال نشده.", // NEW
  shortDraft: "پیش‌نویس چیزی از موجودی کم نمی‌کند؛ برای ثبت در انتظار متریال، وضعیت را «در انتظار» یا «پرداخت‌شده» بگذارید.", // NEW
  shortAction: "ثبت در انتظار متریال", // NEW
  shortFormIncomplete: "برای ثبت، بقیهٔ فرم هم باید کامل باشد (مثلاً روش پرداخت)؛ موارد کم‌شده را در خلاصهٔ فروش ببینید.", // NEW
  shortSaving: "در حال ثبت…", // NEW
  shortChecking: "در حال بررسی موجودی…", // NEW
  warnTitle: "این فروش موجودی مورد نیاز سفارش‌های در انتظار را می‌گیرد", // NEW
  warnRow: (name: string, after: string, waiting: string, unit: string) =>
    `«${name}»: بعد از این فروش ${after} ${unit} می‌ماند و سفارش‌های در انتظار متریال ${waiting} ${unit} لازم دارند.`, // NEW
  warnNote: "موجودی رزرو نمی‌شود؛ پیش از برداشت می‌پرسیم که این فروش هم در انتظار متریال بماند یا نه.", // NEW
  saveFailedTitle: "ثبت سفارش انجام نشد",

  // success
  successTitle: "فروش ثبت شد",
  tileTotal: "مبلغ کل",
  tileProfit: "سود",
  tileItems: "اقلام",
  units: (n: number) => `${formatNumber(n)} عدد`,
  stockNote: (qty: number, kitName: string | null) =>
    kitName
      ? `موجودی ${formatNumber(qty)} کالا و ۱ «${kitName}» کسر شد.`
      : `موجودی ${formatNumber(qty)} کالا کسر شد.`,
  stockNoteDraft: "پیش‌نویس ذخیره شد؛ موجودی تغییری نکرد.",
  stockNoteWaiting:
    "سفارش در انتظار متریال ثبت شد؛ موجودی کم نشد و تا «ساخت و ارسال» در هیچ گزارشی حساب نمی‌شود.", // NEW
  waitingPageLink: "رفتن به سفارش‌های در انتظار متریال", // NEW
  printInvoice: "چاپ فاکتور (PDF)",
  viewOrder: "مشاهده سفارش",
  newSale: "ثبت فروش جدید",
  toastTitle: (inv: string) => `سفارش ${inv} ذخیره شد`,
  toastBody: "موجودی و گزارش‌ها به‌روز شدند.",
  toastBodyWaiting: "موجودی کم نشد؛ تا «ساخت و ارسال» در گزارش‌ها نیست.", // NEW

  // load states
  loadErrorTitle: "فهرست محصولات و کیت‌های بسته‌بندی بارگذاری نشد",
  loadErrorTitleMobile: "فهرست محصولات بارگذاری نشد",
  loadErrorBody:
    "بدون موجودی و بهای تمام‌شده به‌روز نمی‌توان فروش را ثبت کرد. اتصال را بررسی کنید و دوباره تلاش کنید.",
  loadErrorBodyMobile: "بدون موجودی و بهای تمام‌شده به‌روز نمی‌توان فروش را ثبت کرد.",
  retry: "تلاش دوباره",
  productsUnavailable: "محصولات در دسترس نیستند",
  emptyTitle: "برای ثبت فروش، ابتدا محصول تعریف کنید",
  emptyBody:
    "هنوز هیچ محصولی ثبت نشده است. هر محصول به قیمت خرده، قیمت عمده و بهای تمام‌شده نیاز دارد تا سود هر فروش درست محاسبه شود.",
  emptyTitleMobile: "ابتدا محصول تعریف کنید",
  emptyBodyMobile: "هر محصول به قیمت خرده، قیمت عمده و بهای تمام‌شده نیاز دارد تا سود هر فروش محاسبه شود.",
  addProduct: "افزودن محصول",
  defineKit: "تعریف کیت بسته‌بندی",
} as const
