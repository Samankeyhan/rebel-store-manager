/** Copy of the login, the own account and the notices about access. // NEW file */

import { toPersianDigits } from "@/lib/persian-numbers"

export const A = {
  loading: "در حال بارگذاری", // NEW

  title: "ورود", // NEW
  username: "نام کاربری", // NEW
  password: "رمز", // NEW
  show: "نمایش رمز", // NEW
  hide: "پنهان کردن رمز", // NEW
  submit: "ورود", // NEW
  missing: "نام کاربری و رمز را وارد کنید.", // NEW
  forgot: "رمز را فراموش کرده‌اید؟ از مدیر رمز تازه بگیرید.", // NEW
  noUsersTitle: "هنوز کاربری ساخته نشده است", // NEW
  noUsersBody: "روی رایانه‌ای که برنامه در آن نصب است، فایل زیر را باز کنید و اولین مدیر را بسازید. بعد این صفحه را تازه کنید.", // NEW
  noUsersFile: "users-rebel.cmd",
  refresh: "تازه کردن", // NEW

  errorTitle: "اتصال به سرور برقرار نشد", // NEW
  errorBody: "داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  retry: "تلاش دوباره", // NEW

  endedTitle: "دوباره وارد شوید", // NEW
  endedBody: "نشست شما تمام شده است. چیزی که در صفحه نوشته‌اید سر جایش می‌ماند.", // NEW
  toLogin: "رفتن به صفحهٔ ورود", // NEW

  readOnlyTitle: "فقط مشاهده", // NEW
  readOnlyBody: "این صفحه برای ثبت است و دسترسی شما فقط برای دیدن است.", // NEW
  managersTitle: "فقط برای مدیر", // NEW
  managersBody: "کاربران را فقط مدیر می‌بیند و تغییر می‌دهد.", // NEW
  toDashboard: "رفتن به داشبورد", // NEW

  accountTitle: "حساب من", // NEW
  name: "نام", // NEW
  role: "نقش", // NEW
  mobile: "موبایل", // NEW
  mobilePlaceholder: "۰۹۱۲۰۰۰۰۰۰۰", // NEW
  mobileHelp: "هنوز استفاده‌ای ندارد؛ برای ورود با پیامک در آینده است.", // NEW
  save: "ذخیره", // NEW
  mobileSaved: "شمارهٔ موبایل ذخیره شد", // NEW
  mobileCleared: "شمارهٔ موبایل پاک شد", // NEW

  passwordTitle: "تغییر رمز", // NEW
  forcedTitle: "رمز خودتان را انتخاب کنید", // NEW
  forcedBody: "با رمز یک‌بارمصرف وارد شده‌اید. پیش از ادامه، رمزی انتخاب کنید که فقط خودتان بدانید.", // NEW
  current: "رمز فعلی", // NEW
  currentOneTime: "رمز یک‌بارمصرف", // NEW
  next: "رمز تازه", // NEW
  repeat: "تکرار رمز تازه", // NEW
  rule: `دست‌کم ${toPersianDigits(10)} نویسه؛ چند کلمهٔ بی‌ربط پشت سر هم رمز خوبی است.`, // NEW
  tooShort: `رمز باید دست‌کم ${toPersianDigits(10)} نویسه باشد.`, // NEW
  notSame: "تکرار رمز با رمز تازه یکی نیست.", // NEW
  enterCurrent: "رمز فعلی را وارد کنید.", // NEW
  others: "با تغییر رمز، حساب شما در دستگاه‌های دیگر بسته می‌شود.", // NEW
  change: "تغییر رمز", // NEW
  changed: "رمز تغییر کرد", // NEW
  close: "بستن", // NEW

  menuAria: "حساب کاربری", // NEW
  logout: "خروج", // NEW
  logoutFailed: "خروج انجام نشد؛ اتصال را بررسی کنید و دوباره امتحان کنید.", // NEW
}

const ROLE_NAMES: Record<string, string> = { MANAGER: "مدیر", VIEWER: "بازدیدکننده" } // NEW
export const roleName = (role: string): string => ROLE_NAMES[role] ?? role
