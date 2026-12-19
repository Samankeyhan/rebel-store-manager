/**
 * «نقدینگی» screen copy (accounting-rules §26). // NEW file
 * No design exists for this screen: every string is NEW.
 */

import { currencyLabel } from "../../lib/money.ts"
import { formatJalali } from "../../lib/jalali.ts"
import { jalaliMonthName } from "../../lib/jalali.ts"

const day = (iso: string) => formatJalali(iso, "yyyy/MM/dd")
export const monthTitle = (m: { jalali_year: number; jalali_month: number }) => jalaliMonthName(m.jalali_year, m.jalali_month)

export const C = {
  intro:
    "پایان هر ماه، موجودی بانک را وارد کنید (جمع همهٔ حساب‌ها و صندوق). برنامه با پول در راه، موجودی انبار و بدهی‌ها، «ارزش خالص» کسب‌وکار را حساب می‌کند و می‌گوید در آن ماه چه چیز آن را تغییر داده است.", // NEW
  retry: "تلاش دوباره", // NEW
  loadingAria: "در حال بارگذاری نقدینگی", // NEW
  errorTitle: "اطلاعات نقدینگی بارگذاری نشد", // NEW
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  emptyTitle: "هنوز ماهی تمام نشده است", // NEW
  emptyBody: "وقتی اولین ماه کاری تمام شد، می‌توانید موجودی بانکش را اینجا ثبت کنید.", // NEW

  // ── reminder (also on the dashboard) ──
  reminder: (month: string) => `موجودی بانک پایان ${month} ثبت نشده`, // NEW
  reminderCta: "ثبت موجودی بانک", // NEW

  // ── a month ──
  enter: "ثبت موجودی بانک", // NEW
  edit: "ویرایش", // NEW
  notEntered: "موجودی بانک این ماه ثبت نشده", // NEW
  untilDay: (iso: string) => `تا ${day(iso)}`, // NEW
  has: "دارایی‌ها", // NEW
  owes: "بدهی‌ها", // NEW
  worth: "ارزش خالص", // NEW
  bank: "موجودی بانک", // NEW
  toCome: "پول در راه", // NEW
  toComeHelp: "پول سفارش‌های ثبت‌شده که هنوز به حساب نرسیده (درگاه، پرداخت‌نشده، امانی).", // NEW
  toComeUnknown: (amount: string) => `پول در راه سفارش‌های ساخته‌نشده (${amount}) در دارایی‌ها نیامده.`, // NEW
  stock: "موجودی انبار به بهای تمام‌شده", // NEW
  stockParts: (products: string, materials: string) => `محصولات ${products} · متریال ${materials}`, // NEW
  goodsOut: "کالای نزد امانت‌گیرها (بهای تمام‌شده)", // NEW
  payables: "بدهی به تأمین‌کنندگان", // NEW
  advances: "پیش‌دریافت سفارش‌های ساخته‌نشده", // NEW
  loanDeposit: "سپردهٔ نزد بانک (وام)", // NEW
  loanOwed: "اصل وام باقی‌مانده", // NEW
  loanReceived: "دریافت وام", // NEW
  loanRepaid: "بازپرداخت اصل وام", // NEW
  loanInterest: "سود و کارمزد وام (در سود خالص بالا آمده)", // NEW
  loanNoEffect: "اثر بر ارزش: ۰ — هم داشته‌ها و هم بدهی‌ها به‌اندازهٔ برابر تغییر می‌کنند.", // NEW
  stockInfo:
    "موجودی انبار شامل: محصول‌هایی که موجودی و بهای تمام‌شده دارند (فعال یا غیرفعال) و هر متریالِ موجودی‌دار (مواد اولیه و بسته‌بندی). شامل نیست: محصول بدون بهای تمام‌شده، خدمات، و کالای نزد امانت‌گیر که جدا می‌آید. قیمت‌گذاری با بهای تمام‌شدهٔ روزی است که موجودی بانک آن ماه برای اولین بار ثبت شد و بعد ثابت می‌ماند.", // NEW
  stockInfoTitle: "موجودی انبار چه چیزهایی را شامل می‌شود؟", // NEW

  // ── change and its explanation ──
  firstMonth: "این اولین ماه ثبت‌شده است؛ چیزی برای مقایسه نیست.", // NEW
  changeTitle: (iso: string) => `تغییر ارزش نسبت به ${day(iso)}`, // NEW
  changeUp: "افزایش", // NEW
  changeDown: "کاهش", // NEW
  explainTitle: "چرا؟", // NEW
  accrual: "سود خالص دوره (سود و زیان)", // NEW
  settlementDiff: "تفاوت تسویه‌ها", // NEW
  withdrawn: "برداشت شرکا", // NEW
  deposited: "واریز شرکا", // NEW
  expected: "تغییر مورد انتظار", // NEW
  unexplained: "تفاوت توضیح‌داده‌نشده", // NEW
  unexplainedHelp:
    "پولی که دفترها از آن خبر ندارند: خرجی که هزینه ثبت نشده، اصلاح شمارش موجودی، «ثبت بها»، خدمات خریداری‌شده و هنوز مصرف‌نشده، یا تغییر بها. منفی یعنی پول کمتر از انتظار است.", // NEW
  summaryOver: (amount: string) => `در این بازه ${amount} بیشتر از سود قابل تقسیمِ رسیده برداشت شد`, // NEW
  summaryUnder: (amount: string) => `در این بازه ${amount} کمتر از سود قابل تقسیمِ رسیده برداشت شد`, // NEW
  summaryEven: "در این بازه برداشت خالص برابر سود قابل تقسیمِ رسیده بود", // NEW

  // ── the entry dialog ──
  dialogTitle: (month: string) => `موجودی بانک پایان ${month}`, // NEW
  amount: "موجودی بانک", // NEW
  amountHelp: (iso: string) => `جمع پول واقعی کسب‌وکار در همهٔ حساب‌ها و صندوق در پایان ${day(iso)}؛ صفر یا بیشتر.`, // NEW
  amountRequired: "مبلغ را وارد کنید", // NEW
  note: "یادداشت", // NEW
  save: "ذخیره", // NEW
  cancel: "انصراف", // NEW
  close: "بستن", // NEW
  notEnded: "این ماه هنوز تمام نشده است؛ موجودی بانک را بعد از پایان ماه ثبت کنید.", // NEW
  toastSaved: "موجودی بانک ذخیره شد", // NEW
  saveFailed: "ذخیره نشد", // NEW
  get unit() {
    return currencyLabel()
  },
}
