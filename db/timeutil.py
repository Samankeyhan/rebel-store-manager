"""All timezone handling: moments stored in UTC, local date-range filters, `parse_calendar_date`.
`today_local(conn)` is the only source of "today" for business rules — never `date.today()`/`datetime.now()`. Tests monkeypatch `today_local` in the module under test."""

import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from db.errors import ErrorCode, ValidationError

DEFAULT_TIMEZONE = "Asia/Tehran"
UTC = timezone.utc

# The years a date may have: outside them, time-zone and Jalali arithmetic can overflow.
MIN_YEAR = 1900
MAX_YEAR = 2999

_DATE_FORMAT = "%Y-%m-%d"
_DATETIME_FORMAT = "%Y-%m-%d %H:%M"
_STORED_FORMAT = "%Y-%m-%d %H:%M:%S"


def _get_timezone(conn: sqlite3.Connection | None = None) -> ZoneInfo:
    if conn is not None:
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'timezone'"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is not None and row[0]:
            return ZoneInfo(row[0])
    return ZoneInfo(DEFAULT_TIMEZONE)


def _local_to_utc_text(local_naive: datetime, tz: ZoneInfo) -> str:
    aware_local = local_naive.replace(tzinfo=tz)
    return aware_local.astimezone(UTC).strftime(_STORED_FORMAT)


def now_utc() -> str:
    return datetime.now(UTC).strftime(_STORED_FORMAT)


def shift_moment(moment: str, seconds: int) -> str:
    """A stored UTC moment `seconds` later (earlier when negative)."""
    return (datetime.strptime(moment, _STORED_FORMAT) + timedelta(seconds=seconds)).strftime(_STORED_FORMAT)


def seconds_between(start: str, end: str) -> int:
    """Seconds from one stored UTC moment to another."""
    return int((datetime.strptime(end, _STORED_FORMAT) - datetime.strptime(start, _STORED_FORMAT)).total_seconds())


def normalize_record_date(value: str, conn: sqlite3.Connection | None = None) -> str:
    """Convert a caller-supplied local record date/time to a stored UTC string.

    Accepts "YYYY-MM-DD" (local midnight of that day; a sale uses
    `normalize_sale_date` instead) or "YYYY-MM-DD HH:MM" (that local wall-clock time).
    """
    stripped = value.strip()
    tz = _get_timezone(conn)
    for fmt in (_DATETIME_FORMAT, _DATE_FORMAT):
        try:
            local_naive = datetime.strptime(stripped, fmt)
        except ValueError:
            continue
        return _local_to_utc_text(local_naive, tz)
    raise ValidationError(
        f"Invalid date '{value}'. Expected 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'.",
        field="date",
    )


def moment_from_iso(value: str) -> str:
    """An ISO 8601 moment with its offset ("2026-12-27T13:44:13.75Z") as the stored UTC text."""
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("a moment needs its offset")
    return moment.astimezone(UTC).strftime(_STORED_FORMAT)


def local_minute(moment_utc: str, conn: sqlite3.Connection | None = None) -> str:
    """A stored UTC moment as the local "YYYY-MM-DD HH:MM" that `normalize_sale_date` takes."""
    moment = datetime.strptime(moment_utc, _STORED_FORMAT).replace(tzinfo=UTC)
    return moment.astimezone(_get_timezone(conn)).strftime(_DATETIME_FORMAT)


def day_sale_moment(day: date, conn: sqlite3.Connection | None = None) -> str:
    """The stored UTC moment of a sale on local calendar `day` that has no time of its own: the current moment when
    `day` is the current local day, else 23:59:59 local of `day`, so a backdated sale sorts after the sales already
    entered on that day (accounting-rules section 7, Backdated orders). Callers refuse a future day themselves."""
    now = now_utc()
    if local_day(now, conn) == day:
        return now
    return _local_to_utc_text(datetime.combine(day, time(23, 59, 59)), _get_timezone(conn))


def normalize_sale_date(value: str, conn: sqlite3.Connection | None = None) -> str:
    """`normalize_record_date` for a sale: "YYYY-MM-DD HH:MM" is that local time; a bare day is `day_sale_moment`."""
    moment = normalize_record_date(value, conn)
    try:
        day = parse_calendar_date(value.strip())
    except ValidationError:
        return moment
    return day_sale_moment(day, conn)


def validate_calendar_date(value: str) -> str:
    """Validate a local calendar-day string ("YYYY-MM-DD"), returned unchanged.

    Used for fields that mean a whole local day rather than a moment in time
    (e.g. profit_distributions.period_start/period_end) — no UTC conversion.
    """
    stripped = value.strip()
    try:
        datetime.strptime(stripped, _DATE_FORMAT)
    except ValueError:
        raise ValidationError(
            f"Invalid date '{value}'. Expected 'YYYY-MM-DD'.", field="date"
        ) from None
    return stripped


def parse_calendar_date(value: str) -> date:
    """A validated local calendar-day string ("YYYY-MM-DD") as a date."""
    return datetime.strptime(validate_calendar_date(value), _DATE_FORMAT).date()


def now_local(conn: sqlite3.Connection | None = None) -> datetime:
    """The current moment in the store timezone (an aware datetime): for file names and logs, never for business dates."""
    return datetime.now(_get_timezone(conn))


def today_local(conn: sqlite3.Connection | None = None) -> date:
    """Today's calendar day in the store timezone (the `timezone` setting)."""
    return datetime.now(_get_timezone(conn)).date()


def local_day(moment_utc: str, conn: sqlite3.Connection | None = None) -> date:
    """The store-local calendar day of a stored UTC moment ("YYYY-MM-DD HH:MM:SS")."""
    moment = datetime.strptime(moment_utc, _STORED_FORMAT).replace(tzinfo=UTC)
    return moment.astimezone(_get_timezone(conn)).date()


def move_to_local_day(moment_utc: str, day: date, conn: sqlite3.Connection | None = None) -> str:
    """The stored UTC moment moved to local calendar `day`, keeping its local time of day; `local_day` of the
    result is always `day` (a local time that does not exist on that day, a DST gap, falls back to local midnight)."""
    tz = _get_timezone(conn)
    moment = datetime.strptime(moment_utc, _STORED_FORMAT).replace(tzinfo=UTC)
    local_time = moment.astimezone(tz).time()
    moved = _local_to_utc_text(datetime.combine(day, local_time), tz)
    if local_day(moved, conn) != day:
        moved = _local_to_utc_text(datetime.combine(day, datetime.min.time()), tz)
    return moved


def refuse_future_day(conn: sqlite3.Connection, day: date, field: str) -> None:
    """A record date after today_local() is refused: 422 DATE_IN_FUTURE, details {"today"}, `field` = the date."""
    today = today_local(conn)
    if day > today:
        raise ValidationError(
            f"{field} {day.isoformat()} is in the future (today is {today.isoformat()})",
            field=field,
            code=ErrorCode.DATE_IN_FUTURE,
            details={"today": today.isoformat()},
        )


def _range_day(value: str, field: str) -> datetime:
    try:
        day = datetime.strptime(value.strip(), _DATE_FORMAT)
    except ValueError:
        raise ValidationError(f"Invalid date '{value}'. Expected 'YYYY-MM-DD'.", field=field) from None
    if not MIN_YEAR <= day.year <= MAX_YEAR:
        raise ValidationError(f"Date '{value}' is outside the years {MIN_YEAR}..{MAX_YEAR}.", field=field)
    return day


def to_utc_range(
    start_date: str | None,
    end_date: str | None,
    conn: sqlite3.Connection | None = None,
) -> tuple[str | None, str | None]:
    """Convert a local calendar-day [start_date, end_date] range to a UTC
    [start, end) range suitable for `stored_value >= start AND stored_value < end`.

    Either bound may be omitted (None in, None out). A day that does not exist, or a year outside
    MIN_YEAR..MAX_YEAR, is a ValidationError (field start_date / end_date).
    """
    tz = _get_timezone(conn)
    start_utc = None
    end_exclusive_utc = None

    if start_date is not None:
        start_utc = _local_to_utc_text(_range_day(start_date, "start_date"), tz)

    if end_date is not None:
        end_exclusive_utc = _local_to_utc_text(_range_day(end_date, "end_date") + timedelta(days=1), tz)

    return start_utc, end_exclusive_utc
