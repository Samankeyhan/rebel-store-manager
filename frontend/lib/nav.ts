import {
  Banknote,
  Box,
  ChartColumn,
  ClipboardList,
  Coins,
  CreditCard,
  Factory,
  HandCoins,
  Hourglass,
  Handshake,
  Landmark,
  LayoutDashboard,
  Mail,
  Package,
  ReceiptText,
  Settings,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  SlidersHorizontal,
  Store,
  Truck,
  UserCog,
  Users,
  Wallet,
  Warehouse,
  type LucideIcon,
} from "lucide-react"
import type { NavCounter } from "@/lib/nav-counts"
import type { Permission } from "@/lib/session"

/**
 * `needs`: what the role must be allowed to do to use the screen (nothing: every logged-in user reads it).
 * `counter`: the number shown beside the item, and on its group while that is closed (lib/nav-counts.ts).
 */
export type NavItem = { href: string; title: string; icon: LucideIcon; needs?: Permission; counter?: NavCounter }
/** `id` is what the browser remembers (lib/nav-open.ts): the title may change, the id may not. */
export type NavGroup = { id: string; title: string; icon: LucideIcon; items: NavItem[] }
export type NavEntry = NavItem | NavGroup

/**
 * The menu, in its order: items that are always there, and groups that open and close. The one source of the sidebar, the
 * top-bar title and the page stubs. Moving an item is moving its line; keep an item on one line (scripts/check-writes.mjs
 * reads this file).
 */
export const NAV_MENU: NavEntry[] = [
  { href: "/", title: "داشبورد", icon: LayoutDashboard },
  { href: "/sales/new", title: "ثبت فروش", icon: ShoppingCart, needs: "write" },
  {
    id: "sales",
    title: "فروش", // NEW
    icon: ShoppingBag,
    items: [
      { href: "/orders", title: "سفارش‌ها", icon: ReceiptText, counter: "sazito" },
      { href: "/orders/awaiting", title: "در انتظار متریال", icon: Hourglass, counter: "awaiting" },
      { href: "/consignment", title: "امانی", icon: Handshake },
      { href: "/postage", title: "ارسال پستی", icon: Mail },
    ],
  },
  {
    id: "stock",
    title: "انبار و تولید", // NEW
    icon: Warehouse,
    items: [
      { href: "/products", title: "محصولات و متریال", icon: Package },
      { href: "/production", title: "تولید", icon: Factory },
      { href: "/packaging", title: "بسته‌بندی", icon: Box },
      { href: "/adjustments", title: "تعدیل موجودی", icon: SlidersHorizontal },
      { href: "/stocktake", title: "شمارش موجودی", icon: ClipboardList, needs: "write" },
    ],
  },
  {
    id: "buying",
    title: "خرید و هزینه", // NEW
    icon: CreditCard,
    items: [
      { href: "/purchases", title: "خریدها", icon: Truck },
      { href: "/suppliers", title: "تأمین‌کنندگان", icon: Store },
      { href: "/expenses", title: "هزینه‌ها", icon: Wallet },
    ],
  },
  {
    id: "money",
    title: "مالی", // NEW
    icon: Coins,
    items: [
      { href: "/settlements", title: "تسویه‌ها", icon: HandCoins },
      { href: "/cash-position", title: "نقدینگی", icon: Landmark },
      { href: "/loans", title: "وام‌ها", icon: Banknote },
      { href: "/partners", title: "شرکا", icon: Users },
      { href: "/reports", title: "گزارش‌ها", icon: ChartColumn },
    ],
  },
  {
    id: "admin",
    title: "مدیریت", // NEW
    icon: ShieldCheck,
    items: [
      { href: "/users", title: "کاربران", icon: UserCog, needs: "manage_users" },
      { href: "/settings", title: "تنظیمات", icon: Settings },
    ],
  },
]

export const isGroup = (entry: NavEntry): entry is NavGroup => "items" in entry

/** Every screen of the menu, whatever its group. */
export const NAV_ITEMS: NavItem[] = NAV_MENU.flatMap((entry) => (isGroup(entry) ? entry.items : [entry]))

/** The menu of a role: without the items it may not use, and without a group that has none left. */
export function menuFor(allowed: (needs: Permission) => boolean): NavEntry[] {
  const shown = (item: NavItem) => !item.needs || allowed(item.needs)
  return NAV_MENU.flatMap((entry): NavEntry[] => {
    if (!isGroup(entry)) return shown(entry) ? [entry] : []
    const items = entry.items.filter(shown)
    return items.length > 0 ? [{ ...entry, items }] : []
  })
}

/** Screens that are not in the menu: the top-bar title, and what they need. */
const OTHER_SCREENS: { href: string; title?: string; needs?: Permission }[] = [
  { href: "/account", title: "حساب من" }, // NEW
  { href: "/consignment/new", needs: "write" },
]

// trailingSlash: true means usePathname() returns "/orders/"; compare without it.
function normalize(path: string): string {
  return path.length > 1 ? path.replace(/\/+$/, "") : path
}

/** The nav item for a pathname: exact match, else the longest prefix match. */
export function findNavItem(pathname: string): NavItem | undefined {
  const path = normalize(pathname)
  return (
    NAV_ITEMS.find((item) => item.href === path) ??
    NAV_ITEMS.filter(
      (item) => item.href !== "/" && path.startsWith(item.href + "/")
    ).sort((a, b) => b.href.length - a.href.length)[0]
  )
}

const under = (path: string, href: string) => path === href || path.startsWith(href + "/")

/** The group that holds the screen at `pathname`; none for the items at the top and for screens outside the menu. */
export function findNavGroup(pathname: string): NavGroup | undefined {
  const item = findNavItem(pathname)
  return item && NAV_MENU.filter(isGroup).find((group) => group.items.includes(item))
}

export function screenTitle(pathname: string): string {
  const path = normalize(pathname)
  return OTHER_SCREENS.find((s) => s.title && under(path, s.href))?.title ?? findNavItem(pathname)?.title ?? ""
}

/** What the screen at `pathname` needs beyond being logged in. */
export function screenNeeds(pathname: string): Permission | undefined {
  const path = normalize(pathname)
  return [...OTHER_SCREENS, ...NAV_ITEMS].find((s) => s.needs && under(path, s.href))?.needs
}

export function getNavItem(href: string): NavItem {
  const item = NAV_ITEMS.find((i) => i.href === href)
  if (!item) throw new Error(`No nav item for ${href}`)
  return item
}
