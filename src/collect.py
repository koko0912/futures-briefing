"""Collect KOSPI200 futures data from Daum and store it in data/.

usage: python src/collect.py morning   # ~07:30 KST, after the night session closes
       python src/collect.py close     # ~16:10 KST, after the day session closes
"""
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402
import daum  # noqa: E402

KST = timezone(timedelta(hours=9))
ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
COLS = ["date", "close", "volume", "oi", "foreign", "inst", "indiv"]


def _w(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _investor_fields(obj):
    """Pick investor-looking numeric fields from a raw snapshot (names not documented)."""
    out = {}
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(v, (dict, list)):
                    stack.append(v)
                elif isinstance(v, (int, float)) and any(t in k.lower() for t in ("foreign", "institution", "private", "unsettled")):
                    out[k] = v
        elif isinstance(cur, list):
            stack.extend(cur)
    return out


def save_history(code):
    rows = daum.days(code)
    path = os.path.join(ROOT, "history", f"{code}.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        for d in reversed(rows):  # oldest first
            w.writerow([d["date"][:10], d["tradePrice"], d["accTradeVolume"], d["unsettledVolume"],
                        d["foreignSettlement"], d["institutionSettlement"], d["privateSettlement"]])
    return len(rows), rows[0]["date"][:10] if rows else None


def main(mode):
    now = datetime.now(KST)
    today = now.date()
    c = contracts.front_and_next(today)
    log = {"run_at_kst": now.isoformat(timespec="seconds"), "mode": mode, "contracts": c}

    snap = daum.snapshot(c["front"]["code"])
    _w(os.path.join(ROOT, "snapshots", f"{today}_{mode}.json"), snap)
    inv = _investor_fields(snap)
    log["snapshot_investor_fields"] = inv

    if mode == "morning":
        # Night session has ended; today's investor total so far = night session only (hypothesis to verify).
        _w(os.path.join(ROOT, "night", f"{today}.json"), {"date": str(today), "fields": inv})
    else:
        for key in ("front", "next"):
            n, last = save_history(c[key]["code"])
            log[f"{key}_rows"], log[f"{key}_last_date"] = n, last
        log["is_trading_day"] = log.get("front_last_date") == str(today)

    _w(os.path.join(ROOT, "runs", f"{today}_{mode}.json"), log)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "close")
