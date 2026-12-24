/**
 * Partners screen copy («شرکا»). // NEW file
 * No design exists for this screen: every string is NEW. Relative imports
 * only, so lib/partners.test.mjs can load it.
 */

import { currencyLabel, formatMoney } from "../../lib/money.ts"
import { formatJalali } from "../../lib/jalali.ts"
import { formatNumber, toPersianDigits } from "../../lib/persian-numbers.ts"
import { bpText, type AdvanceWarning, type PartnerRefusal, type PercentError } from "../../lib/partners.ts"

const day = (iso: string) => formatJalali(iso, "yyyy/MM/dd")

export const S = {
  tabsLabel: "بخش‌های شرکا", // NEW
  tabBalances: "مانده‌ها", // NEW
  tabMovements: "برداشت و واریز", // NEW
  tabClosings: "بستن دوره", // NEW
  close: "بستن", // NEW
  cancel: "انصراف", // NEW
  save: "ذخیره", // NEW
  retry: "تلاش دوباره", // NEW
  loadingAria: "در حال بارگذاری", // NEW
  nil: "—", // NEW
  errorTitle: "اطلاعات شرکا بارگذاری نشد", // NEW
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  today: "امروز", // NEW
  note: "یادداشت", // NEW
  get unit() {
    return currencyLabel()
  },

  // ── balances ──
  intro: "سود هر ماه به نسبت سهم همان ماه به حساب هر شریک می‌رود (به روش نقدی: وقتی پولش رسیده باشد).", // NEW
  recordMovement: "ثبت برداشت / واریز", // NEW
  editShares: "تغییر سهم‌ها", // NEW
  showInactive: "نمایش شرکای غیرفعال", // NEW
  emptyTitle: "هنوز شریکی ثبت نشده است", // NEW
  emptyBody: "با «تغییر سهم‌ها» شرکا و درصد هرکدام را وارد کنید.", // NEW
  shareNow: (bp: number) => `سهم فعلی ${bpText(bp)}٪`, // NEW
  noShareNow: "بدون سهم", // NEW
  inactive: "غیرفعال", // NEW
  earned: "سود سهم او", // NEW
  accrual: (v: number) => `برای اطلاع، بر پایه سود و زیان: ${formatMoney(v)}`, // NEW
  withdrawn: "برداشت‌ها", // NEW
  deposited: "واریزها", // NEW
  owed: "سود برداشت‌نشده", // NEW
  advance: "پیش‌برداشت", // NEW
  even: "تسویه است", // NEW
  totalTitle: "جمع همه شرکا", // NEW
  available: "قابل تقسیم", // NEW
  unallocated: (v: number) => `${formatMoney(v)} از سود هنوز سهم کسی نیست.`, // NEW
  noShareSetTitle: "سهم‌ها تعیین نشده‌اند", // NEW
  noShareSetBody: "تا وقتی سهم‌ها را با «تغییر سهم‌ها» ثبت نکنید، سودی به حساب کسی نمی‌رود.", // NEW
  details: "جزئیات", // NEW

  // ── movements ──
  withdrawal: "برداشت", // NEW
  deposit: "واریز", // NEW
  colDate: "تاریخ", // NEW
  colPartner: "شریک", // NEW
  colKind: "نوع", // NEW
  colAmount: "مبلغ", // NEW
  colActions: "عملیات", // NEW
  allPartners: "همه شرکا", // NEW
  filterPartner: "فیلتر شریک", // NEW
  fromPayout: "از پرداخت سود قبلی", // NEW
  edit: "ویرایش", // NEW
  remove: "حذف", // NEW
  noMovementsTitle: "هنوز برداشت یا واریزی ثبت نشده است", // NEW
  noMovementsBody: "هر شریک هر روز هر مبلغی بردارد، این‌جا ثبت می‌شود.", // NEW
  deleteTitle: (kind: string) => `حذف ${kind}`, // NEW
  confirmDelete: "حذف شود", // NEW

  // ── movement form ──
  addMovementTitle: "ثبت برداشت / واریز", // NEW
  editMovementTitle: "ویرایش برداشت / واریز", // NEW
  partner: "شریک", // NEW
  choosePartner: "انتخاب شریک", // NEW
  kindLabel: "نوع", // NEW
  amount: "مبلغ", // NEW
  date: "تاریخ", // NEW
  depositHelp: "واریز یعنی شریک پولی به فروشگاه برگردانده یا سرمایه اضافه کرده است.", // NEW
  partnerRequired: "شریک را انتخاب کنید.", // NEW
  amountRequired: "مبلغ را وارد کنید.", // NEW
  amountZero: "مبلغ باید بیشتر از صفر باشد.", // NEW
  balanceAfter: "ماندهٔ شریک پس از این ثبت", // NEW
  toastSaved: "ثبت شد.", // NEW
  toastDeleted: "حذف شد.", // NEW

  // ── shares ──
  sharesTitle: "تغییر سهم‌ها", // NEW
  sharesHelp: "سهم‌های تازه از اول ماه انتخاب‌شده اعمال می‌شود و ماه‌های قبل دست نمی‌خورند. سهم خالی یا صفر یعنی آن شریک از آن ماه سهمی ندارد.", // NEW
  startMonth: "از ماه", // NEW
  addPartner: "شریک تازه", // NEW
  removeRow: "برداشتن این ردیف", // NEW
  name: "نام", // NEW
  nameRequired: "نام را وارد کنید.", // NEW
  nameTaken: "شریکی با این نام ثبت شده است.", // NEW
  percentAria: (label: string) => `درصد ${label}`, // NEW
  total: "جمع", // NEW
  percent: (text: string) => `${text}٪`, // NEW
  totalOk: "درست است", // NEW
  totalInvalid: "یکی از درصدها درست نیست", // NEW
  totalUnder: (t: string) => `${t}٪ کم است`, // NEW
  totalOver: (t: string) => `${t}٪ زیاد است`, // NEW
  historyTitle: "تاریخچهٔ سهم‌ها", // NEW
  historyFrom: (month: string) => `از ${month}`, // NEW
  deleteSet: "حذف این تغییر", // NEW
  deleteSetBody: "سهم‌ها به تغییر قبلی برمی‌گردد و ماندهٔ شرکا دوباره حساب می‌شود.", // NEW
  toastShares: "سهم‌ها ذخیره شد.", // NEW

  // ── partner page ──
  back: "بازگشت به شرکا", // NEW
  notFound: "این شریک پیدا نشد", // NEW
  monthsTitle: "ماه به ماه", // NEW
  colMonth: "ماه", // NEW
  colShare: "سهم", // NEW
  colEarned: "سود سهم", // NEW
  colAccrual: "بر پایه سود و زیان", // NEW
  colRunning: "مانده", // NEW
  movementsTitle: "برداشت‌ها و واریزها", // NEW
  settle: "تسویه", // NEW
  profitToCome: "سهم از سود در راه", // NEW
  profitToComeCurrent: "پس از دریافت به شرکای فعلی می‌رسد", // NEW
  profitToComeNew: "پس از دریافت با سهم جدید حساب می‌شود", // NEW
  settleHelp: "این شریک دیگر سهمی ندارد؛ «تسویه» برداشت یا واریز آخر را برای صفر شدن مانده آماده می‌کند.", // NEW
  editPartner: "ویرایش", // NEW
  editTitle: "ویرایش شریک", // NEW
  fieldName: "نام", // NEW
  fieldPhone: "تلفن", // NEW
  fieldNotes: "یادداشت", // NEW
  toastUpdated: "تغییرها ذخیره شد", // NEW
  reactivate: "فعال‌سازی دوباره", // NEW
  reactivateTitle: (name: string) => `فعال‌سازی دوبارهٔ ${name}`, // NEW
  reactivateBody: "با فعال‌سازی سهمی از سود به او داده نمی‌شود. برای سهم دادن، «تغییر سهم‌ها» را ثبت کنید.", // NEW
  confirmReactivate: "فعال شود", // NEW
  toastReactivated: "شریک دوباره فعال شد", // NEW
  deactivate: "غیرفعال‌سازی", // NEW
  deactivateTitle: (name: string) => `غیرفعال‌سازی ${name}`, // NEW
  deactivateBody: "سابقه و ماندهٔ او می‌ماند و در جمع‌ها حساب می‌شود، ولی در فهرست مانده‌ها پنهان می‌شود. هر وقت خواستید از صفحهٔ او دوباره فعالش کنید.", // NEW
  confirmDeactivate: "غیرفعال شود", // NEW
  toastDeactivated: "شریک غیرفعال شد.", // NEW

  // ── closings ──
  closingsIntro: "بستن دوره اختیاری است: روزهای تا آن تاریخ قفل می‌شوند و سود آن دوره ثبت می‌شود. برداشت‌ها ربطی به آن ندارند.", // NEW
  closePeriod: "بستن دوره", // NEW
  closingsEmptyTitle: "هنوز دوره‌ای بسته نشده است", // NEW
  closingsEmptyBody: "هر وقت حساب یک دوره قطعی شد، آن را ببندید.", // NEW
  period: (from: string, to: string) => `${day(from)} تا ${day(to)}`, // NEW
  atClosing: "سود خالص هنگام بستن", // NEW
  now: "سود خالص امروز", // NEW
  change: "تغییر از زمان بستن", // NEW
  distributableAtClosing: "قابل تقسیم هنگام بستن", // NEW
  distributableNow: "قابل تقسیم امروز", // NEW
  reopened: "بازگشایی‌شده", // NEW
  fromPayoutClosing: (v: number) => `از پرداخت سود قبلی (${formatMoney(v)})`, // NEW
  reopen: "بازگشایی", // NEW
  reopenTitle: "بازگشایی آخرین دوره", // NEW
  reopenBody: "قفل روزهای این دوره برداشته می‌شود. سابقهٔ بستن در فهرست می‌ماند.", // NEW
  confirmReopen: "بازگشایی شود", // NEW
  closeTitle: "بستن دوره", // NEW
  periodEnd: "تا تاریخ", // NEW
  previewRange: "دوره", // NEW
  previewProfit: "سود خالص", // NEW
  previewDistributable: "سود قابل تقسیم (نقدی)", // NEW
  closeHelp: "پس از بستن، مبلغ و تاریخ ثبت‌های این روزها تغییر نمی‌کند.", // NEW
  confirmClose: "دوره بسته شود", // NEW
  toastClosed: "دوره بسته شد.", // NEW
  toastReopened: "دوره بازگشایی شد.", // NEW
}

export function advanceWarningText(w: NonNullable<AdvanceWarning>): string {
  return w.kind === "new"
    ? `با این برداشت، ${formatMoney(w.advance)} پیش‌برداشت خواهید داشت` // NEW
    : `پیش‌برداشت از ${formatMoney(w.from)} به ${formatMoney(w.to)} می‌رسد` // NEW
}

export function percentErrorText(error: PercentError): string {
  switch (error) {
    case "empty":
      return "درصد را وارد کنید." // NEW
    case "format":
      return "فقط عدد وارد کنید." // NEW
    case "decimals":
      return `حداکثر ${toPersianDigits("2")} رقم اعشار.` // NEW
    case "range":
      return `درصد باید بین ${formatNumber(0)} و ${formatNumber(100)} باشد.` // NEW
  }
}

export function refusalText(r: PartnerRefusal): string {
  switch (r.kind) {
    case "shareSum":
      return r.total === null ? "جمع سهم‌ها باید دقیقاً ۱۰۰ باشد." : `جمع سهم‌ها ${bpText(r.total)}٪ است؛ باید دقیقاً ۱۰۰ باشد.` // NEW
    case "monthPast":
      return "سهم ماه‌های گذشته تغییر نمی‌کند؛ ماه جاری یا یکی از ماه‌های بعد را انتخاب کنید." // NEW
    case "setNotDeletable":
      return "این تغییر سهم دیگر حذف‌شدنی نیست." // NEW
    case "hasShare":
      return "این شریک هنوز سهم دارد. اول با «تغییر سهم‌ها» سهم او را بردارید." // NEW
    case "fromPayout":
      return "این برداشت از پرداخت سود قبلی آمده و تغییر یا حذف نمی‌شود." // NEW
    case "closingNotAfterLast":
      return r.periodEnd === null
        ? "تاریخ باید بعد از آخرین دورهٔ بسته‌شده باشد." // NEW
        : `تاریخ باید بعد از ${day(r.periodEnd)} (آخرین دورهٔ بسته‌شده) باشد.` // NEW
    case "closingNotLatest":
      return "فقط آخرین دورهٔ بسته‌شده بازگشایی می‌شود." // NEW
    case "closingReopened":
      return "این دوره قبلاً بازگشایی شده است." // NEW
    case "dateFuture":
      return "تاریخ نمی‌تواند در آینده باشد." // NEW
  }
}
