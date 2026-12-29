"use client"

import * as React from "react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import { ChevronDown } from "lucide-react"
import { BrandMark } from "@/components/brand"
import { N } from "@/components/common/copy"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar"
import { getAwaiting, getSazitoStatus } from "@/lib/api"
import { APP_NAME } from "@/lib/brand"
import { NAV_MENU, findNavGroup, findNavItem, isGroup, menuFor, type NavGroup, type NavItem } from "@/lib/nav"
import { countsOf, getNavCounts, getServerNavCounts, setNavCount, subscribeNavCounts, type NavCounts } from "@/lib/nav-counts"
import { groupIsOpen, readOpenGroups, saveOpenGroups, toggleGroup, type OpenGroups } from "@/lib/nav-open"
import { formatNumber } from "@/lib/persian-numbers"
import { can } from "@/lib/session"
import { useSession } from "@/lib/use-session"
import { cn } from "@/lib/utils"

const GROUP_IDS = NAV_MENU.filter(isGroup).map((group) => group.id)
/** Rows a finger can hit in the phone's menu. */
const TAP = "max-md:h-11 max-md:text-[15px]"

/** The numbers of the menu, asked again on every page; a failed request shows none. */
function useNavCounts(pathname: string): NavCounts {
  React.useEffect(() => {
    let current = true
    getAwaiting().catch(() => {
      if (current) setNavCount("awaiting", null)
    })
    getSazitoStatus().catch(() => {
      if (current) setNavCount("sazito", null)
    })
    return () => {
      current = false
    }
  }, [pathname])
  return React.useSyncExternalStore(subscribeNavCounts, getNavCounts, getServerNavCounts)
}

/** Two numbers beside one another (a closed group) each carry the icon of their item, so they can be told apart. */
function CountBadges({ items, counts }: { items: NavItem[]; counts: NavCounts }) {
  const shown = countsOf(items, counts)
  return shown.map(({ counter, count }) => (
    <span
      key={counter}
      title={N.counters[counter](count)}
      className="flex h-5 min-w-5 shrink-0 items-center justify-center gap-1 rounded-full bg-sidebar-primary px-1.5 text-xs font-bold text-sidebar-primary-foreground tabular-nums"
    >
      {shown.length > 1 && <CounterIcon item={items.find((item) => item.counter === counter)} />}
      <span aria-hidden>{formatNumber(count)}</span>
      <span className="sr-only">{N.counters[counter](count)}</span>
    </span>
  ))
}

function CounterIcon({ item }: { item: NavItem | undefined }) {
  return item ? <item.icon aria-hidden className="size-3!" /> : null
}

type RowProps = { counts: NavCounts; activeHref: string | undefined; onNavigate: () => void }

function NavLink({ item, counts, activeHref, onNavigate }: RowProps & { item: NavItem }) {
  const active = activeHref === item.href
  return (
    <Link href={item.href} aria-current={active ? "page" : undefined} onClick={onNavigate}>
      <item.icon aria-hidden />
      <span className="min-w-0 flex-1 truncate">{item.title}</span>
      <CountBadges items={[item]} counts={counts} />
    </Link>
  )
}

/** The group in the open sidebar and in the phone's menu: a button that shows or hides its items. */
function GroupRow({ group, open, onToggle, ...row }: RowProps & { group: NavGroup; open: boolean; onToggle: () => void }) {
  const id = React.useId()
  const holdsPage = group.items.some((item) => item.href === row.activeHref)
  return (
    <SidebarMenuItem>
      <SidebarMenuButton aria-expanded={open} aria-controls={id} isActive={holdsPage && !open} onClick={onToggle} className={cn(TAP, "cursor-pointer")}>
        <group.icon aria-hidden />
        <span className="min-w-0 flex-1 truncate">{group.title}</span>
        {!open && <CountBadges items={group.items} counts={row.counts} />}
        <ChevronDown aria-hidden className={cn("transition-transform", open && "rotate-180")} />
      </SidebarMenuButton>
      <SidebarMenuSub id={id} hidden={!open} aria-label={group.title}>
        {open &&
          group.items.map((item) => (
            <SidebarMenuSubItem key={item.href}>
              <SidebarMenuSubButton asChild isActive={row.activeHref === item.href} className={cn("h-8", TAP)}>
                {NavLink({ item, ...row })}
              </SidebarMenuSubButton>
            </SidebarMenuSubItem>
          ))}
      </SidebarMenuSub>
    </SidebarMenuItem>
  )
}

/** Which group's list hangs beside the collapsed sidebar: opened by the mouse passing over it, or by a click or a key. */
type Flyout = { id: string; by: "hover" | "press" } | null

/** The group in the collapsed sidebar: its icon, and its items in a list beside it. */
function GroupFlyout({
  group,
  flyout,
  setFlyout,
  ...row
}: RowProps & { group: NavGroup; flyout: Flyout; setFlyout: React.Dispatch<React.SetStateAction<Flyout>> }) {
  const content = React.useRef<HTMLDivElement>(null)
  const timer = React.useRef<number | undefined>(undefined)
  /** Pressed open: closing gives the focus back to the icon. The mouse passing by never moves it. */
  const pressed = React.useRef(false)
  const by = flyout?.id === group.id ? flyout.by : null
  const holdsPage = group.items.some((item) => item.href === row.activeHref)
  const close = () => setFlyout((now) => (now?.id === group.id ? null : now))
  const press = () => {
    pressed.current = true
    setFlyout({ id: group.id, by: "press" })
  }
  const stay = () => window.clearTimeout(timer.current)
  const enter = (e: React.PointerEvent) => {
    stay()
    if (e.pointerType !== "mouse" || by != null) return
    pressed.current = false
    setFlyout({ id: group.id, by: "hover" })
  }
  /** A moment to reach the list; one that was pressed open stays until it is closed. */
  const leave = () => {
    stay()
    timer.current = window.setTimeout(() => setFlyout((now) => (now?.id === group.id && now.by === "hover" ? null : now)), 200)
  }
  React.useEffect(() => () => window.clearTimeout(timer.current), [])

  return (
    <SidebarMenuItem>
      <Popover open={by != null} onOpenChange={(open) => (open ? press() : close())}>
        <PopoverTrigger asChild>
          <SidebarMenuButton
            isActive={holdsPage}
            className="cursor-pointer"
            onPointerEnter={enter}
            onPointerLeave={leave}
            onClick={(e) => {
              if (by !== "hover") return
              // Already there because of the mouse: the press keeps it instead of closing it.
              e.preventDefault()
              press()
              content.current?.querySelector("a")?.focus()
            }}
          >
            <group.icon aria-hidden />
            <span className="sr-only">{group.title}</span>
            {countsOf(group.items, row.counts).map(({ counter, count }) => (
              <span key={counter} className="sr-only">
                {N.counters[counter](count)}
              </span>
            ))}
          </SidebarMenuButton>
        </PopoverTrigger>
        {countsOf(group.items, row.counts).length > 0 && (
          <span aria-hidden className="pointer-events-none absolute end-0.5 top-0.5 size-2 rounded-full bg-sidebar-primary ring-2 ring-sidebar" />
        )}
        <PopoverContent
          ref={content}
          // The sidebar is on the right edge of the screen, so its lists open inward.
          side="left"
          align="start"
          sideOffset={8}
          aria-label={group.title}
          className="w-56 gap-1 bg-sidebar p-2 text-sidebar-foreground ring-sidebar-border"
          onPointerEnter={stay}
          onPointerLeave={leave}
          onOpenAutoFocus={(e) => {
            if (by === "hover") e.preventDefault()
          }}
          onCloseAutoFocus={(e) => {
            if (!pressed.current) e.preventDefault()
          }}
        >
          <span aria-hidden className="px-2 pt-1 pb-0.5 text-xs font-semibold text-sidebar-foreground/70">
            {group.title}
          </span>
          <ul className="flex flex-col gap-1">
            {group.items.map((item) => (
              <li key={item.href}>
                <SidebarMenuSubButton asChild isActive={row.activeHref === item.href} className="h-9 translate-x-0 rtl:translate-x-0">
                  {NavLink({ item, ...row })}
                </SidebarMenuSubButton>
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
    </SidebarMenuItem>
  )
}

export function AppSidebar() {
  const pathname = usePathname()
  const session = useSession()
  const { state, isMobile, setOpenMobile } = useSidebar()
  const counts = useNavCounts(pathname)
  const [flyout, setFlyout] = React.useState<Flyout>(null)
  // Drawn only after the login is known, so never in the static export: the storage can be read right away.
  const [groups, setGroups] = React.useState<OpenGroups>(() => ({ open: readOpenGroups(GROUP_IDS), closedHere: false }))
  const [page, setPage] = React.useState(pathname)
  if (page !== pathname) {
    // Another page: its group opens, also when it was closed on the page before.
    setPage(pathname)
    setGroups({ ...groups, closedHere: false })
  }

  const currentGroup = findNavGroup(pathname)?.id
  const toggle = (id: string) => {
    const next = toggleGroup(groups, id, currentGroup)
    setGroups(next)
    saveOpenGroups(next.open)
  }
  const row: RowProps = {
    counts,
    activeHref: findNavItem(pathname)?.href,
    onNavigate: () => {
      setFlyout(null)
      setOpenMobile(false)
    },
  }
  const collapsed = state === "collapsed" && !isMobile

  return (
    <Sidebar side="right" collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild>
              <Link href="/" onClick={row.onNavigate}>
                <BrandMark />
                <span className="truncate text-base font-bold">{APP_NAME}</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <nav aria-label={N.menu}>
              <SidebarMenu className="gap-0.5">
                {menuFor((needs) => can(needs, session)).map((entry) =>
                  !isGroup(entry) ? (
                    <SidebarMenuItem key={entry.href}>
                      <SidebarMenuButton asChild isActive={row.activeHref === entry.href} tooltip={entry.title} className={TAP}>
                        {NavLink({ item: entry, ...row })}
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ) : collapsed ? (
                    <GroupFlyout key={entry.id} group={entry} flyout={flyout} setFlyout={setFlyout} {...row} />
                  ) : (
                    <GroupRow key={entry.id} group={entry} open={groupIsOpen(groups, entry.id, currentGroup)} onToggle={() => toggle(entry.id)} {...row} />
                  )
                )}
              </SidebarMenu>
            </nav>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarRail />
    </Sidebar>
  )
}
