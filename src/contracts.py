"""KOSPI200 futures contract codes and expiry dates.

Code format (ISIN): KR4 + A01 (KOSPI200 futures) + year char + month char + 000 + check digit.
  year char  : last digit of year (2026 -> '6')
  month char : 3, 6, 9, C (Dec)
Verified 2026-12-02: Dec-2026 = KR4A016C0004, Mar-2027 = KR4A01730006.

Expiry = second Thursday of Mar/Jun/Sep/Dec. (If it falls on a holiday KRX moves it
earlier; that case is not handled here and must be checked manually.)
"""
from datetime import date, timedelta

MONTH_CHAR = {3: "3", 6: "6", 9: "9", 12: "C"}

# KRX weekday holidays (knowledge/calendar.md). Extend every year.
HOLIDAYS = {
    "2026-12-25", "2026-12-31",
    "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01", "2027-05-03", "2027-05-05", "2027-05-13",
    "2027-07-19", "2027-08-16", "2027-09-14", "2027-09-15", "2027-09-16", "2027-10-04", "2027-10-11",
    "2027-12-27", "2027-12-31",
}


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS


def trading_days_left(today: date, until: date) -> int:
    """Trading days after `today` up to and including `until`."""
    n, d = 0, today + timedelta(days=1)
    while d <= until:
        n += is_trading_day(d)
        d += timedelta(days=1)
    return n


def _isin_check(body: str) -> str:
    digits = "".join(str(int(c, 36)) for c in body)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
        total += d // 10 + d % 10
    return str((10 - total % 10) % 10)


def code_for(year: int, month: int, product: str = "A01") -> str:
    body = f"KR4{product}{year % 10}{MONTH_CHAR[month]}000"
    return body + _isin_check(body)


def expiry(year: int, month: int) -> date:
    d = date(year, month, 1)
    first_thu = d + timedelta(days=(3 - d.weekday()) % 7)
    return first_thu + timedelta(days=7)


def quarter_months(start: date, n: int = 3):
    """Yield (year, month) of the next n quarterly contracts not yet expired on `start`."""
    y, m = start.year, start.month
    out = []
    while len(out) < n:
        if m in MONTH_CHAR and expiry(y, m) >= start:
            out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def front_and_next(today: date):
    (y1, m1), (y2, m2) = quarter_months(today, 2)
    prev_y, prev_m = (y1, m1 - 3) if m1 > 3 else (y1 - 1, 12)
    return {
        "front": {"code": code_for(y1, m1), "label": f"{y1}-{m1:02d}", "expiry": expiry(y1, m1).isoformat()},
        "next": {"code": code_for(y2, m2), "label": f"{y2}-{m2:02d}", "expiry": expiry(y2, m2).isoformat()},
        "prev_expiry": expiry(prev_y, prev_m).isoformat(),
    }


if __name__ == "__main__":
    assert code_for(2026, 12) == "KR4A016C0004"
    assert code_for(2027, 3) == "KR4A01730006"
    assert expiry(2026, 12) == date(2026, 12, 10)
    assert expiry(2026, 9) == date(2026, 9, 10)
    print(front_and_next(date(2026, 12, 2)))
    print(front_and_next(date(2026, 12, 11)))
