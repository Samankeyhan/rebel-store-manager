/**
 * The orders list's page size, kept in the URL as ?size=. Dependency-free so it can be unit-tested with
 * `node --test` (see page-size.test.mjs).
 */

export const PAGE_SIZES = [12, 25, 50, 100] as const
export const DEFAULT_PAGE_SIZE = 25

/** The URL's value when it is one of the offered sizes, else the default. */
export function readPageSize(value: string | null): number {
  return PAGE_SIZES.find((size) => String(size) === value) ?? DEFAULT_PAGE_SIZE
}

/** At least 1, so an empty list still has a first page. */
export function pageCountFor(rows: number, size: number): number {
  return Math.max(1, Math.ceil(rows / size))
}
