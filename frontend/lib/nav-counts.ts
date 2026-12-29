/**
 * The numbers beside menu items (`counter` in lib/nav.ts). Whoever loads the figure puts it here (`getAwaiting` and
 * `getSazitoStatus` in lib/api.ts do), so the menu follows the page: it changes as soon as the waiting page has sent an order.
 * No React and no imports, so `npm test` can run it.
 */

export type NavCounter = "awaiting" | "sazito"
/** A counter that is absent is unknown: not loaded yet, or the request failed. */
export type NavCounts = Readonly<Partial<Record<NavCounter, number>>>

const NONE: NavCounts = {}
let counts: NavCounts = NONE
const listeners = new Set<() => void>()

export const getNavCounts = (): NavCounts => counts
/** The static export is built without figures. */
export const getServerNavCounts = (): NavCounts => NONE

export function subscribeNavCounts(listener: () => void): () => void {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

/** `null`: unknown, so nothing is shown rather than an old number. */
export function setNavCount(counter: NavCounter, count: number | null): void {
  if ((counts[counter] ?? null) === count) return
  const next = { ...counts }
  if (count == null) delete next[counter]
  else next[counter] = count
  counts = next
  for (const listener of [...listeners]) listener()
}

/** The counters of these items that have something to show: a 0 and an unknown are left out. */
export function countsOf(items: readonly { counter?: NavCounter }[], from: NavCounts): { counter: NavCounter; count: number }[] {
  return items.flatMap(({ counter }) => {
    const count = counter && from[counter]
    return counter && count ? [{ counter, count }] : []
  })
}
