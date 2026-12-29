/**
 * Which groups of the side menu are open. The groups the user opened are remembered in this browser; the group of the
 * current page opens by itself, is not remembered for that, and may be closed until the next page.
 * No React and no imports, so `npm test` can run it.
 */

const KEY = "rebel.menu.open.v1"

type Store = Pick<Storage, "getItem" | "setItem">

/** Null when the browser gives no storage at all (blocked: even reading the property throws). */
function browserStore(): Store | null {
  try {
    return globalThis.localStorage ?? null
  } catch {
    return null
  }
}

/** The remembered groups, only those that still exist; none when nothing (readable) is stored. */
export function readOpenGroups(known: readonly string[], store: Store | null = browserStore()): string[] {
  try {
    const saved: unknown = JSON.parse(store?.getItem(KEY) ?? "[]")
    return Array.isArray(saved) ? known.filter((id) => saved.includes(id)) : []
  } catch {
    return []
  }
}

/** Without storage the menu works the same and forgets at the next load. */
export function saveOpenGroups(open: readonly string[], store: Store | null = browserStore()): void {
  try {
    store?.setItem(KEY, JSON.stringify(open))
  } catch {
    // Full or blocked: nothing to do.
  }
}

/** `closedHere`: the user closed the current page's group, on this page. */
export type OpenGroups = { open: readonly string[]; closedHere: boolean }

/** `current`: the id of the current page's group, if it has one. */
export function groupIsOpen(state: OpenGroups, id: string, current: string | undefined): boolean {
  return id === current ? !state.closedHere : state.open.includes(id)
}

export function toggleGroup(state: OpenGroups, id: string, current: string | undefined): OpenGroups {
  const close = groupIsOpen(state, id, current)
  const others = state.open.filter((other) => other !== id)
  return {
    open: close ? others : [...others, id],
    closedHere: id === current ? close : state.closedHere,
  }
}
