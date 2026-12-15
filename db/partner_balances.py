"""What each partner has earned, taken and put back (docs/accounting-rules.md section 11). Read-only.
Earned = each Jalali month's distributable profit (`distributions.get_distributable_by_month`) split by the shares in force
that month with `distributions.compute_share_amounts`; the accrual net profit is split the same way for information only.
Balance = earned − withdrawals + deposits; the balances sum to what is available to distribute."""

import sqlite3
from datetime import date, timedelta

from db.cash_profit import get_money_to_come
from db.distributions import compute_share_amounts, get_distributable_by_month
from db.errors import NotFoundError
from db.jalali import to_jalali
from db.partner_money import (
    DEPOSIT,
    WITHDRAWAL,
    get_partner_movement,
    list_partner_movements,
    signed_amount,
)
from db.partner_shares import current_month_start, has_current_or_later_share, load_share_sets, set_in_force
from db.partners import list_partners
from db.reports import get_profit_and_loss
from db.timeutil import parse_calendar_date

TOTAL_KEYS = ("earned", "earned_accrual", "withdrawn", "deposited", "balance")


def split_month(share_set: dict | None, total: int) -> dict[int, int]:
    """{partner_id: share of `total`} under a share set (the section 11 rounding)."""
    if share_set is None:
        return {}
    partners = [
        {"id": line["partner_id"], "current_percentage": line["basis_points"] / 100} for line in share_set["lines"]
    ]
    return {s["partner_id"]: s["amount"] for s in compute_share_amounts(partners, total)}


def partner_ledger(conn: sqlite3.Connection) -> dict:
    """{today, months, unallocated, available}: one entry per Jalali month of the by-month table, with
    partners: {partner_id: {share_bp, earned, earned_accrual, withdrawn, deposited, balance (running)}}."""
    table = get_distributable_by_month(conn)
    today = parse_calendar_date(table["today"])
    sets = load_share_sets(conn)
    movements = list_partner_movements(conn)
    for movement in movements:
        movement["month"] = to_jalali(parse_calendar_date(movement["day"]))[:2]

    running: dict[int, int] = {}
    months: list[dict] = []
    unallocated = 0
    for month in table["months"]:
        start, end = parse_calendar_date(month["start_date"]), parse_calendar_date(month["end_date"])
        key = (month["jalali_year"], month["jalali_month"])
        share_set = set_in_force(sets, start)
        earned = split_month(share_set, month["distributable_profit"])
        accrual_net = get_profit_and_loss(conn, start.isoformat(), min(end, today).isoformat())["net_profit"]
        accrual = split_month(share_set, accrual_net)
        if share_set is None:
            unallocated += month["distributable_profit"]
        shares = {line["partner_id"]: line["basis_points"] for line in share_set["lines"]} if share_set else {}

        entries: dict[int, dict] = {}
        month_moves = [m for m in movements if m["month"] == key]
        for partner_id in set(shares) | {m["partner_id"] for m in month_moves} | set(running):
            withdrawn = sum(m["amount"] for m in month_moves if m["partner_id"] == partner_id and m["kind"] == WITHDRAWAL)
            deposited = sum(m["amount"] for m in month_moves if m["partner_id"] == partner_id and m["kind"] == DEPOSIT)
            running[partner_id] = running.get(partner_id, 0) + earned.get(partner_id, 0) - withdrawn + deposited
            entries[partner_id] = {
                "share_bp": shares.get(partner_id, 0),
                "earned": earned.get(partner_id, 0),
                "earned_accrual": accrual.get(partner_id, 0),
                "withdrawn": withdrawn,
                "deposited": deposited,
                "balance": running[partner_id],
            }
        months.append({**{k: month[k] for k in ("jalali_year", "jalali_month", "start_date", "end_date",
                                                "distributable_profit")}, "partners": entries})
    return {"today": today.isoformat(), "months": months, "unallocated": unallocated,
            "available": table["total"]["available"]}


def _summary(partner: dict, ledger: dict, current_shares: dict[int, int], without_share: bool) -> dict:
    entries = [m["partners"][partner["id"]] for m in ledger["months"] if partner["id"] in m["partners"]]
    return {
        "partner_id": partner["id"],
        "name": partner["name"],
        "is_active": partner["is_active"],
        "share_bp": current_shares.get(partner["id"], 0),
        "leaving": int(not partner["is_active"] or without_share),
        "earned": sum(e["earned"] for e in entries),
        "earned_accrual": sum(e["earned_accrual"] for e in entries),
        "withdrawn": sum(e["withdrawn"] for e in entries),
        "deposited": sum(e["deposited"] for e in entries),
        "balance": entries[-1]["balance"] if entries else 0,
        "has_history": int(any(e["earned"] or e["earned_accrual"] or e["withdrawn"] or e["deposited"] for e in entries)),
    }


def _current_shares(conn: sqlite3.Connection, today: date) -> dict[int, int]:
    found = set_in_force(load_share_sets(conn), today - timedelta(days=to_jalali(today)[2] - 1))
    return {} if found is None else {line["partner_id"]: line["basis_points"] for line in found["lines"]}


def _without_share(conn: sqlite3.Connection, partner_id: int) -> bool:
    """Share sets exist and none in force now or later gives this partner a share."""
    return bool(load_share_sets(conn)) and not has_current_or_later_share(conn, partner_id)


def get_partner_balances(conn: sqlite3.Connection) -> dict:
    """{today, partners (all, inactive included), total, unallocated, available, has_share_set}."""
    ledger = partner_ledger(conn)
    today = parse_calendar_date(ledger["today"])
    current = _current_shares(conn, today)
    partners = [
        _summary(p, ledger, current, _without_share(conn, p["id"]))
        for p in list_partners(conn, active_only=False)
    ]
    return {
        "today": ledger["today"],
        "partners": partners,
        "total": {key: sum(p[key] for p in partners) for key in TOTAL_KEYS},
        "unallocated": ledger["unallocated"],
        "available": ledger["available"],
        "has_share_set": int(bool(load_share_sets(conn))),
    }


def get_profit_to_come_shares(conn: sqlite3.Connection) -> dict:
    """For information (section 11): each partner's share, under the shares in force this month, of the profit still to come
    (`cash_profit.get_money_to_come`, today). It goes to the partners of the month it arrives in, so a partner who leaves or
    whose share drops before then does not receive it. `share_bp` / `amount` are under the set in force this month (0 for a
    partner it leaves out); `last_share_bp` / `last_amount` are under the latest set up to this month that gave the partner
    a share: what a partner who has left held, the gap section 11 shows. Changes no balance. {as_of, profit_to_come,
    unknown_profit_cash, has_share_set, partners: [{partner_id, name, is_active, share_bp, amount, last_share_bp,
    last_amount}]}."""
    to_come = get_money_to_come(conn)
    profit = to_come["total"]["profit"]
    sets = load_share_sets(conn)
    month_start = current_month_start(conn)
    share_set = set_in_force(sets, month_start)
    amounts = split_month(share_set, profit)
    shares = {line["partner_id"]: line["basis_points"] for line in share_set["lines"]} if share_set else {}
    # newest first: the latest set up to this month in which the partner has a share
    started = [s for s in reversed(sets) if s["effective_from"] <= month_start] or sets[:1]

    def last_share(partner_id: int) -> tuple[int, int]:
        for s in started:
            if any(line["partner_id"] == partner_id and line["basis_points"] > 0 for line in s["lines"]):
                bp = next(line["basis_points"] for line in s["lines"] if line["partner_id"] == partner_id)
                return bp, split_month(s, profit)[partner_id]
        return 0, 0
    return {
        "as_of": to_come["as_of"],
        "profit_to_come": profit,
        "unknown_profit_cash": to_come["total"]["unknown_profit_cash"],
        "has_share_set": int(share_set is not None),
        "partners": [
            {"partner_id": p["id"], "name": p["name"], "is_active": p["is_active"],
             "share_bp": shares.get(p["id"], 0), "amount": amounts.get(p["id"], 0),
             "last_share_bp": last_share(p["id"])[0], "last_amount": last_share(p["id"])[1]}
            for p in list_partners(conn, active_only=False)
        ],
    }


def get_partner_detail(conn: sqlite3.Connection, partner_id: int) -> dict:
    """The partner's summary, month by month (months with a share or a movement) and movements (newest first)."""
    partner = next((p for p in list_partners(conn, active_only=False) if p["id"] == partner_id), None)
    if partner is None:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    ledger = partner_ledger(conn)
    today = parse_calendar_date(ledger["today"])
    summary = _summary(partner, ledger, _current_shares(conn, today), _without_share(conn, partner_id))
    months = []
    for month in ledger["months"]:
        entry = month["partners"].get(partner_id)
        if entry is None or not (entry["share_bp"] or entry["earned"] or entry["withdrawn"] or entry["deposited"]):
            continue
        months.append({**{k: month[k] for k in ("jalali_year", "jalali_month", "start_date", "end_date",
                                                "distributable_profit")}, **entry})
    return {"today": ledger["today"], **summary, "months": months,
            "movements": list_partner_movements(conn, partner_id)}


def preview_partner_movement(
    conn: sqlite3.Connection,
    partner_id: int,
    kind: str,
    amount: int,
    exclude_movement_id: int | None = None,
) -> dict:
    """The balance before and after a new movement (or an edit of `exclude_movement_id`), compared with today's balance.
    Never writes and never refuses an advance."""
    balances = {p["partner_id"]: p["balance"] for p in get_partner_balances(conn)["partners"]}
    if partner_id not in balances:
        raise NotFoundError(f"Partner with id {partner_id} does not exist")
    before = balances[partner_id]
    if exclude_movement_id is not None:
        old = get_partner_movement(conn, exclude_movement_id)
        if old["partner_id"] == partner_id:
            before += signed_amount(old["kind"], old["amount"])
    after = before - signed_amount(kind, amount)
    return {
        "balance_before": before,
        "balance_after": after,
        "advance_after": max(0, -after),
        "makes_or_deepens_advance": int(after < 0 and after < before),
    }
