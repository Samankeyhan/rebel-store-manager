import {
  Banknote,
  Box,
  ChartColumn,
  ClipboardList,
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
  ShoppingCart,
  SlidersHorizontal,
  Store,
  Truck,
  UserCog,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react"
import type { Permission } from "@/lib/session"

/** `needs`: what the role must be allowed to do to use the screen (nothing: every logged-in user reads it). */
export type NavItem = { href: string; title: string; icon: LucideIcon; needs?: Permission }

/** Single source for the sidebar, the top-bar title and the page stubs. */
export const NAV_ITEMS: NavItem[] = [
  { href: "/", title: "داشبورد", icon: LayoutDashboard },
  { href: "/sales/new", title: "ثبت فروش", icon: ShoppingCart, needs: "write" },
  { href: "/orders", title: "سفارش‌ها", icon: ReceiptText },
  { href: "/orders/awaiting", title: "در انتظار متریال", icon: Hourglass }, // NEW
  { href: "/consignment", title: "امانی", icon: Handshake }, // NEW
  { href: "/settlements", title: "تسویه‌ها", icon: HandCoins },
  { href: "/products", title: "محصولات و متریال", icon: Package },
  { href: "/production", title: "تولید", icon: Factory },
  { href: "/purchases", title: "خریدها", icon: Truck },
  { href: "/packaging", title: "بسته‌بندی", icon: Box },
  { href: "/postage", title: "ارسال پستی", icon: Mail },
  { href: "/adjustments", title: "تعدیل موجودی", icon: SlidersHorizontal },
  { href: "/stocktake", title: "شمارش موجودی", icon: ClipboardList, needs: "write" },
  { href: "/expenses", title: "هزینه‌ها", icon: Wallet },
  { href: "/reports", title: "گزارش‌ها", icon: ChartColumn },
  { href: "/cash-position", title: "نقدینگی", icon: Landmark }, // NEW
  { href: "/loans", title: "وام‌ها", icon: Banknote }, // NEW
  { href: "/partners", title: "شرکا", icon: Users },
  { href: "/suppliers", title: "تأمین‌کنندگان", icon: Store },
  { href: "/users", title: "کاربران", icon: UserCog, needs: "manage_users" }, // NEW
  { href: "/settings", title: "تنظیمات", icon: Settings },
]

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
