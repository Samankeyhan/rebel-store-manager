/** «کاربران» copy. // NEW file */

import { toPersianDigits } from "@/lib/persian-numbers"

export const U = {
  add: "کاربر جدید", // NEW
  colName: "نام", // NEW
  colUsername: "نام کاربری", // NEW
  colRole: "نقش", // NEW
  colMobile: "موبایل", // NEW
  colState: "وضعیت", // NEW
  colSeen: "آخرین فعالیت", // NEW
  actions: "عملیات", // NEW
  you: "شما", // NEW
  active: "فعال", // NEW
  inactive: "غیرفعال", // NEW
  oneTime: "منتظر انتخاب رمز", // NEW
  never: "هنوز وارد نشده", // NEW
  seen: (when: string) => `آخرین فعالیت ${when}`, // NEW

  edit: "ویرایش", // NEW
  reset: "بازنشانی رمز", // NEW
  deactivate: "غیرفعال کردن", // NEW
  activate: "فعال کردن", // NEW

  titleNew: "کاربر جدید", // NEW
  titleEdit: "ویرایش کاربر", // NEW
  close: "بستن", // NEW
  name: "نام", // NEW
  namePlaceholder: "مثلاً سارا نمونه", // NEW
  nameRequired: "نام را وارد کنید.", // NEW
  username: "نام کاربری", // NEW
  usernameHelp: "حروف لاتین، بدون فاصله؛ بعد از ساختن تغییر نمی‌کند.", // NEW
  usernameFixed: "نام کاربری تغییر نمی‌کند.", // NEW
  role: "نقش", // NEW
  roleHelp: {
    MANAGER: "همه چیز را می‌بیند، ثبت و تغییر می‌دهد و کاربران را مدیریت می‌کند.", // NEW
    VIEWER: "همه چیز جز کاربران را می‌بیند و چیزی را تغییر نمی‌دهد.", // NEW
  },
  mobile: "موبایل", // NEW
  create: "ساختن کاربر", // NEW
  save: "ذخیره", // NEW
  cancel: "انصراف", // NEW
  created: (name: string) => `کاربر «${name}» ساخته شد`, // NEW
  updated: (name: string) => `تغییرات «${name}» ذخیره شد`, // NEW

  resetTitle: "بازنشانی رمز", // NEW
  resetBody: (name: string) => `رمز «${name}» عوض می‌شود و حساب او در همهٔ دستگاه‌ها بسته می‌شود. رمز یک‌بارمصرف تازه را بعد از این می‌بینید.`, // NEW
  resetSelf: "این حساب خودتان است: بلافاصله بیرون می‌روید و باید با رمز یک‌بارمصرف وارد شوید. برای تغییر رمز خودتان از «حساب من» استفاده کنید.", // NEW
  deactivateTitle: "غیرفعال کردن کاربر", // NEW
  deactivateBody: (name: string) => `«${name}» فوراً بیرون می‌رود و دیگر نمی‌تواند وارد شود. سابقهٔ کارهایش می‌ماند و بعداً می‌توانید دوباره فعالش کنید.`, // NEW
  activateTitle: "فعال کردن کاربر", // NEW
  activateBody: (name: string) => `«${name}» دوباره می‌تواند با رمز قبلی‌اش وارد شود.`, // NEW
  deactivated: (name: string) => `«${name}» غیرفعال شد`, // NEW
  activated: (name: string) => `«${name}» فعال شد`, // NEW

  passwordTitle: "رمز یک‌بارمصرف", // NEW
  passwordBody: (name: string, days: number) =>
    `این رمز را به «${name}» بدهید. تا ${toPersianDigits(days)} روز کار می‌کند و در اولین ورود باید رمز خودش را انتخاب کند.`, // NEW
  passwordOnce: "این رمز فقط همین یک بار نشان داده می‌شود.", // NEW
  copy: "کپی", // NEW
  copied: "کپی شد", // NEW
  copyFailed: "کپی نشد؛ رمز را خودتان انتخاب و کپی کنید.", // NEW
  done: "رمز را برداشتم", // NEW

  emptyTitle: "کاربری نیست", // NEW
  loadingAria: "در حال بارگذاری", // NEW
  errorTitle: "فهرست کاربران بارگذاری نشد", // NEW
  errorBody: "اتصال به سرور برقرار نشد. داده‌های شما سالم است؛ دوباره تلاش کنید.", // NEW
  noConnection: "اتصال به سرور برقرار نشد؛ دوباره تلاش کنید.", // NEW
  retry: "تلاش دوباره", // NEW
}
