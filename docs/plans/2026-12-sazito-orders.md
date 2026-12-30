# Sazito order import: plan and status

Branch `feature/sazito-import`, from `main` at 49136fe. Migration 024. The rules are in `docs/accounting-rules.md` section 29, the server side in
`docs/RUNNING-server.md` section 20. Merged and released on 2026-12-30 (88146ba).

| Part | What | State |
|---|---|---|
| 0 | Read real orders once, by hand, to learn what the documents do not say | done |
| 1 | `db/`: the inbox, the mappings, confirming through `record_order` | done, accepted |
| 2 | `api/`: the GET-only client, the reader, the webhook, the routes | done, accepted |
| 3 | Screens: the queue on the orders page, the settings card | done, accepted; bug hunt accepted (2b74210) |
| 4 | Server: `rebel-sazito`, nginx, `rebel-status`, Bale alerts, the guide | done, accepted |
| 5 | Rehearsal of the update on the newest backup, then the release | released 2026-12-30, start moment 18:00; the first real order is still to come |

## What Sazito's support answered (2026-12-30)

- Amounts are whole Toman, as found in part 0.
- The kind of a Digipay payment is not available: the fee stays 13.2% for all of them.
- There is no read-only or limited API key. The client can send only GET, and a test holds that.
- At most 100 orders a page (20 when not said), 60 requests a minute. The app reads 50 a page and sends at most 20 a minute, all reads together.
- Reading an order does not change its "seen" status on Sazito. The doubt about this from part 0 is over.
- The webhook is made by the shop in Sazito's panel, without a ticket.

## Decided

- A sale price has no default reason: the card asks on every order, offers «بلک فرایدی» with one click, and cannot be confirmed without an answer.
- Every order is confirmed by a person. Each confirmation asks for the packaging kit; a suggestion is chosen beforehand.
- Credit is a discount («اعتبار»). Credit and a code together are one discount with the reason of the larger part; the note lists both.
- Paid ≠ total is shown, and the manager says yes to it.
- The key, the address and the webhook's token are entered on the server at a hidden prompt, and are in one root-only file.
- The start moment is set by the owner on release day; nothing placed before it comes in.

## Open

- The first real order: the products are chosen then (the settings list only products that came in an order).

Settled on release day: the webhook's form has a name, an https address and the two events, no permissions and no token field; Sazito makes the token and shows it. The token arrives in
`Webhook-Token`, as the documents say: a changed note reached the app and was accepted.

## Later, each a slice of its own

- Confirming a clean order automatically (`is_clean`).
- Sending stock to Sazito, and the shipping status. Both write to Sazito: the GET-only rule would have to be opened on purpose.
