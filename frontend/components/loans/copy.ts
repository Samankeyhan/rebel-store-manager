/**
 * «وام‌ها» screen copy (accounting-rules §27). // NEW file
 * No design exists for this screen: every string is NEW.
 */

export const L = {
  intro:
    "وام بدهی است، نه درآمد و نه سود. فقط سود و کارمزد وام هزینه حساب می‌شود (دستهٔ «سود و کارمزد وام») و اصلِ قسط‌ها فقط بدهی را کم می‌کند.", // NEW
  retry: "تلاش دوباره", // NEW
  close: "بستن", // NEW
  cancel: "انصراف", // NEW
  save: "ذخیره", // NEW
  edit: "ویرایش", // NEW
  remove: "حذف", // NEW
  loadingAria: "در حال بارگذاری وام‌ها", // NEW
  errorTitle: "وام‌ها بارگذاری نشد", // NEW
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  emptyTitle: "هنوز وامی ثبت نشده است", // NEW
  emptyBody: "وقتی از بانک وام گرفتید، آن را اینجا ثبت کنید تا قسط‌ها و بدهی‌اش دیده شود و در «نقدینگی» بدهی حساب شود.", // NEW
  newLoan: "وام جدید", // NEW
  totalOwed: "جمع اصل وام باقی‌مانده", // NEW

  // ── list ──
  lender: "وام‌دهنده", // NEW
  received: "تاریخ دریافت", // NEW
  principal: "مبلغ وام", // NEW
  paid: "اصل پرداخت‌شده", // NEW
  remaining: "اصل باقی‌مانده", // NEW
  nextDue: "قسط بعدی", // NEW
  status: "وضعیت", // NEW
  open: "جاری", // NEW
  paidOff: "تسویه‌شده", // NEW
  none: "—", // NEW
  listAria: "فهرست وام‌ها", // NEW

  // ── schedule status ──
  rowPaid: "پرداخت‌شده", // NEW
  rowOverdue: "معوق", // NEW
  rowSoon: "نزدیک سررسید", // NEW
  rowFuture: "آینده", // NEW

  // ── loan form ──
  newTitle: "وام جدید", // NEW
  editTitle: "ویرایش وام", // NEW
  lenderField: "وام‌دهنده (بانک)", // NEW
  receivedField: "روز دریافت", // NEW
  principalField: "مبلغ وام (اصل)", // NEW
  principalHelp: "مبلغ قرارداد، یعنی همان بدهی. آنچه به حساب می‌نشیند کمتر است اگر کارمزد یا سپرده کسر شود.", // NEW
  countField: "تعداد قسط", // NEW
  amountField: "مبلغ هر قسط", // NEW
  firstDueField: "سررسید قسط اول", // NEW
  feeField: "کارمزد اولیه", // NEW
  feeHelp: "از وام کسر می‌شود و همان روز هزینه ثبت می‌شود.", // NEW
  depositField: "سپرده‌ای که بانک نگه می‌دارد", // NEW
  depositHelp: "دارایی است نه هزینه؛ تا روز آزادسازی نزد بانک می‌ماند.", // NEW
  rateField: "نرخ سالانهٔ بانک (٪)", // NEW
  rateHelp: "فقط برای یادداشت. تقسیم سود و اصل از مبلغ و تعداد قسط‌ها حساب می‌شود.", // NEW
  noteField: "یادداشت", // NEW
  termsLocked: "این وام پرداخت دارد؛ فقط وام‌دهنده، نرخ و یادداشت تغییر می‌کند.", // NEW
  previewTitle: "پیش‌نمایش", // NEW
  previewNote: "پیش‌نمایش است؛ ارقام نهایی را سرور حساب می‌کند.", // NEW
  intoBank: "به حساب می‌نشیند", // NEW
  totalInterest: "جمع سود", // NEW
  totalInterestHelp: "تعداد قسط × مبلغ قسط − مبلغ وام (دقیق)", // NEW
  impliedRate: "نرخ سالانهٔ حاصل از قسط‌ها", // NEW
  showSchedule: "جدول اقساط", // NEW
  lenderRequired: "وام‌دهنده را بنویسید.", // NEW
  invalidTerms: "مبلغ وام، تعداد و مبلغ قسط را کامل وارد کنید (جمع قسط‌ها نباید کمتر از مبلغ وام باشد).", // NEW
  rateInvalid: "نرخ را به‌صورت عدد بنویسید (مثلاً ۲۳٫۵).", // NEW

  // ── loan page ──
  back: "همهٔ وام‌ها", // NEW
  notFoundTitle: "این وام پیدا نشد", // NEW
  notFoundBody: "شاید حذف شده باشد.", // NEW
  intoBankLabel: "به حساب نشست", // NEW
  feeLabel: "کارمزد اولیه (هزینه)", // NEW
  depositLabel: "سپرده", // NEW
  depositHeld: "نزد بانک", // NEW
  depositReleasedOn: (day: string) => `آزادشده در ${day}`, // NEW
  releaseDeposit: "آزادسازی سپرده", // NEW
  undoRelease: "برگرداندن آزادسازی", // NEW
  releaseTitle: "آزادسازی سپرده", // NEW
  releaseDay: "روز آزادسازی", // NEW
  remainingLabel: "اصل باقی‌مانده", // NEW
  interestPaid: "سود پرداخت‌شده", // NEW
  interestTotal: "جمع سود قرارداد", // NEW
  installmentsOf: (paid: string, count: string) => `${paid} از ${count} قسط پرداخت شده`, // NEW
  payNext: "پرداخت قسط بعدی", // NEW
  payExtra: "بازپرداخت زودتر از موعد", // NEW
  scheduleTitle: "جدول اقساط", // NEW
  scheduleHelp:
    "ردیف‌های پرداخت‌نشده از اصلِ باقی‌مانده دوباره حساب می‌شوند: بازپرداخت زودتر مدت را کوتاه می‌کند و تفکیک دست‌نویس (جدول بانک) ردیف‌های بعدی را جابه‌جا می‌کند.", // NEW
  colNo: "قسط", // NEW
  colDue: "سررسید", // NEW
  colAmount: "مبلغ", // NEW
  colInterest: "سود", // NEW
  colPrincipal: "اصل", // NEW
  colAfter: "اصل باقی‌مانده", // NEW
  colStatus: "وضعیت", // NEW
  paymentsTitle: "پرداخت‌ها", // NEW
  noPayments: "هنوز پرداختی ثبت نشده است.", // NEW
  colDay: "روز", // NEW
  colKind: "نوع", // NEW
  kindInstallment: "قسط", // NEW
  kindExtra: "بازپرداخت زودتر", // NEW
  expenseNote: "هزینهٔ سود در «هزینه‌ها» ثبت شده", // NEW
  deleteLoan: "حذف وام", // NEW
  deleteLoanTitle: "حذف این وام؟", // NEW
  deleteLoanLines: (lender: string) => [`وام ${lender}`, "هزینهٔ کارمزد اولیه (اگر بود) هم حذف می‌شود."], // NEW
  deleteLoanBlocked: "وام پرداخت‌دار حذف نمی‌شود؛ اول پرداخت‌ها را حذف کنید.", // NEW
  deletePayment: "حذف این پرداخت؟", // NEW
  deletePaymentLines: (day: string, amount: string) => [`پرداخت ${day} به مبلغ ${amount}`, "هزینهٔ سودِ آن هم حذف می‌شود."], // NEW
  toastLoanSaved: "وام ثبت شد", // NEW
  toastLoanUpdated: "وام ذخیره شد", // NEW
  toastLoanDeleted: "وام حذف شد", // NEW
  toastPaymentSaved: "پرداخت ثبت شد", // NEW
  toastPaymentUpdated: "پرداخت ذخیره شد", // NEW
  toastPaymentDeleted: "پرداخت حذف شد", // NEW
  toastDepositReleased: "سپرده آزاد شد", // NEW
  deleting: "در حال حذف…", // NEW

  // ── payment dialog ──
  payTitleInstallment: (n: number | null, fmt: (x: number) => string) => (n ? `پرداخت قسط ${fmt(n)}` : "پرداخت قسط"), // NEW
  payTitleExtra: "بازپرداخت زودتر از موعد", // NEW
  payTitleEdit: "ویرایش پرداخت", // NEW
  payDay: "روز پرداخت", // NEW
  payAmount: "مبلغ پرداخت", // NEW
  payAmountHelp: "مبلغ و روز را می‌شود عوض کرد؛ تفکیک سود و اصل خودکار دوباره حساب می‌شود.", // NEW
  splitTitle: "ویرایش تفکیک", // NEW
  splitHelp: "اگر جدول اقساطِ بانک تفکیک دیگری دارد، همان ارقام را بنویسید؛ ردیف‌های بعدی از اصلِ باقی‌مانده دوباره حساب می‌شوند. جریمهٔ دیرکرد را هم در بخش سود بنویسید.", // NEW
  principalPart: "بخش اصل (بدهی را کم می‌کند)", // NEW
  interestPart: "بخش سود و کارمزد (هزینه)", // NEW
  afterPay: "اصل باقی‌مانده بعد از این پرداخت", // NEW
  extraHelp: "فقط اصل وام کم می‌شود و هزینه‌ای ثبت نمی‌شود؛ مبلغ قسط‌ها همان می‌ماند و تعداد قسط‌ها کمتر می‌شود. اگر بانک سود هم گرفته، در «ویرایش تفکیک» بنویسید.", // NEW
  noteField2: "یادداشت", // NEW
  amountRequired: "مبلغ پرداخت را وارد کنید.", // NEW
  partsInvalid: "مبلغ بخش اصل و سود باید دقیق باشد.", // NEW
  principalTooMuch: "بخش اصل از اصل باقی‌مانده بیشتر است.", // NEW
  beforeReceived: "روز پرداخت نمی‌تواند پیش از روز دریافت وام باشد.", // NEW
  closedEdit: (day: string) => `این پرداخت سود دارد و در دورهٔ بسته‌شده (تا ${day}) است؛ تغییرش ممکن نیست.`, // NEW

  // ── reminder ──
  reminderOverdue: (lender: string, n: string, day: string) => `قسط ${n} وام ${lender} معوق است (سررسید ${day})`, // NEW
  reminderSoon: (lender: string, n: string, day: string) => `قسط ${n} وام ${lender} سررسید ${day} دارد`, // NEW
  reminderCta: "مشاهدهٔ وام", // NEW

  // ── expenses ──
  fromLoan: "از وام", // NEW
  fromLoanTitle: "این هزینه از یک وام آمده است و از صفحهٔ همان وام تغییر می‌کند", // NEW
} as const
