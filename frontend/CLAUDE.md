# frontend/ rules

- Display numbers from the API. Any preview calculation mirrors the backend exactly (like `frontend/lib/costing.ts`) and is labelled as a preview.
- Money is an integer count of Rial end to end: in state, on the wire, in every computation. Toman is a display unit only; the display currency (Settings → «واحد پول») never reaches the API. `frontend/lib/money.ts` is the frontend's only place that converts: Rial = the stored integer, or Toman = Rial ÷ 10 with one decimal digit only when the Rial amount isn't a multiple of 10 (`۱۸۰٬۰۰۰٫۵ تومان` = 1,800,005 Rial).
  - Display every money value with `formatMoney(rial)` or `<Money value={rial} />` (`components/common/money.tsx`), never `formatNumber`, and never rely on a column header for the unit. Operands inside a shown formula use `formatMoneyNumber`; the result carries the unit.
  - Every money input is `MoneyInput` (`components/record-sale/primitives.tsx`): it reports integer Rial, or `null` (reason as `onValue`'s second argument) when the text gives no exact amount: Toman takes at most one decimal, Rial none, no minus sign, nothing beyond 9,007,199,254,740,991 Rial; never rounded. Treat `null` as a blocking error.
  - Unit label via `currencyLabel()`; never hard-code «تومان»/«ریال» (copy objects use getters, e.g. `get unit() { return currencyLabel() }`).
  - Previews (`lib/costing.ts`, record-sale `derive.ts`, postage `figures.ts`) compute in Rial exactly as `db/` does and convert only to display. A preview that multiplies money by a rate must stay exact (BigInt) when the product can pass 9,007,199,254,740,991.
  - Never multiply or divide money by 10 outside `lib/money.ts`. `npm run check:money` must pass.
  - Each page root calls `useCurrency()` (`lib/use-currency.ts`) so a currency switch re-renders the screen without a reload.
- Every displayed non-money number goes through `lib/persian-numbers.ts` (`formatNumber`, `formatQuantity`, `toPersianDigits`); never render a raw number or call `toLocaleString`. If it `console.warn`s about a non-integer, fix the source.
- Every displayed date goes through `formatJalali` (`lib/jalali.ts`); every date input is `JalaliDatePicker` / `JalaliDateRangePicker` (`components/jalali-date-picker.tsx`). State and wire values are Gregorian `"YYYY-MM-DD"`; no timezone math in the frontend.
- Terminology rules are in the root CLAUDE.md.
- Tabular digits are global (`body` enables Vazirmatn's `tnum`); never reset `font-feature-settings` without re-including `"tnum"`.
- RTL: logical properties only (`ms-/me-/ps-/pe-/start-/end-/text-start/text-end/border-s/border-e/rounded-s/rounded-e`), never `ml-/mr-/pl-/pr-/left-/right-/text-left/text-right`; physical sides only for a screen-edge choice (e.g. `<Sidebar side="right">`). Directional icons need `rtl:rotate-180`.
- Works on desktop and mobile; every screen has loading, error and empty states.
- A typed name or note is shown with `ItemName` (`components/common/item-name.tsx`): cards, dialogs and lists wrap it, table cells and buttons use `truncate` (with a tooltip). A long name must never widen the page.
- A failed preview request shows `PreviewError` (`components/common/preview-error.tsx`): the real reason and «تلاش دوباره».
- API access only through `lib/api.ts` (`apiFetch`, `ApiError`, typed helpers). Tell API errors apart by `ApiError.code` / `details` (`lib/error-codes.ts`; codes documented on `db/errors.py` `ErrorCode`), or `field`; never by matching `message` text. Persian error text lives in the feature `copy.ts`; the fallback for every code is `lib/refusal-text.ts`, which `lib/api.ts` puts on `ApiError.message` (a new code needs a text there or `tsc` fails), so a screen with no wording of its own still shows Persian. An error display's `code` is `e.code` when there is one, so «کد خطا» stays hidden for known refusals. Never hand-edit `lib/api-types.ts`; after any `api/schemas` change run `npm run gen:api` (imports `api.main` with the repo `.venv`; no server, no DB).
- Static export (`output: "export"`): no data-fetching server components, route handlers, middleware or `next/image` optimization, no dynamic routes without `generateStaticParams`. Fetch client-side (`"use client"`); read anything time-dependent (e.g. today) on the client, not at build time.
- What the user may do: `useCanWrite()` / `useCan()` (`lib/use-session.ts`), or `<WriteBtn>`, `<WriteOnly>`, `<WriteFields>` (`components/common/write-only.tsx`). A «بازدیدکننده» sees every figure and no button that changes something. `npm run check:writes` must pass; it cannot see a guard on the wrong button, so look at the screen as a viewer too. A screen only for entering data gets `needs: "write"` in `lib/nav.ts`.
- The app's name, the shop's name, the logo, icons, colours and font are in `branding/` only (names through `lib/brand.ts`).
- Navigation lives in `lib/nav.ts` (sidebar, top bar and `PageStub` read it): one list, `NAV_MENU`, of items and groups. Add a screen = one line in its group + `app/<slug>/page.tsx`; keep an item on one line. A number beside an item is a `counter` (`lib/nav-counts.ts`), which its closed group shows too. Which groups are open: `lib/nav-open.ts` (key `rebel.menu.open.v1`).
- Colours: theme tokens (`bg-primary`, `bg-sidebar`, `bg-brand-red`, `text-navy`…; values in `branding/theme.css`, Tailwind names in `app/globals.css`), never raw hex.
- Copy lives in `frontend/components/common/copy.ts` plus a `copy.ts` per feature folder (`frontend/components/<feature>/copy.ts`); mark new strings `// NEW`.
- A name refused as taken (create or rename): `isNameDuplicate(e)` (`lib/error-codes.ts`; `NAME_DUPLICATE` and the two older duplicate codes), message from `nameDuplicateMessage(duplicateEntity(e))` (`components/common/copy.ts`) under the name field; keep the typed input.
- Product/material rows already include `category_name`/`parent_category_name`; don't fetch categories per row.
- Backend gaps go in the report, not fixed here.

## Commands
- Backend (repo root, scratch DB only): `$env:REBEL_DB = "<scratch copy>"; .venv\Scripts\uvicorn api.main:app --port 8000`
- Frontend: `npm run dev` → http://localhost:3000 (API URL via `NEXT_PUBLIC_API_URL`, see `.env.example`); same `REBEL_DB` rule for the API it talks to, which also needs `REBEL_DEV_ORIGINS=http://localhost:3000`.
- `npm run build` (writes `out/`), `npm run lint`, `npx tsc --noEmit`, `npm run gen:api`.
- `npm run check:money`: fails on a hard-coded currency unit, `formatNumber` on money, a money `IntInput`, or ×10 / ÷10 / `RIAL_PER_TOMAN` outside `lib/money.ts`. Run it before finishing any screen.
- `npm run check:writes`: fails on a file that can change something without asking whether the user may (rules at the top of the script).
- `npm test`: Node's built-in runner over `lib/**/*.test.mjs`, for dependency-free `lib/` helpers only (no test framework is installed).
- Stocktake (`lib/stocktake.ts`): the count and its difference are exact BigInt decimals mirroring `db/stocktake.py`; ambiguous number text (`,` or `/`) is refused, not guessed. The draft lives only in `localStorage` (key `rebel.stocktake.draft.v2`), every access wrapped in try/catch.
- Loans (`components/loans/`, routes `/loans`, `/loans/view?id=`): the schedule, the split of a payment and the preview of terms all come from the API (`previewLoan`, `suggestLoanPayment`); the screen only adds the two parts it sends. Expenses made by a loan show «از وام» (link) instead of the edit menu.
