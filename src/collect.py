"""Collect KOSPI200 futures data from Daum and store it in data/.

usage: python src/collect.py morning    # ~07:30 KST, after the night session closes
       python src/collect.py intraday   # 14:00 / 14:45 / 15:20 KST snapshots
       python src/collect.py close      # ~15:50 KST, right after the day session (provisional)
       python src/collect.py final      # ~18:30 KST, re-collect final numbers for the correction check
       python src/collect.py past       # one-off: daily rows of expired quarterly contracts -> data/history_past/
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


def running_today(code):
    """Today's running row (price, volume, OI, investors) from the daily endpoint, if present."""
    rows = daum.days(code, max_pages=1, per_page=2)
    return rows[0] if rows else None


def collect_past():
    """Expired quarterly contracts (2018-2026) for base-rate statistics."""
    out, today = {}, datetime.now(KST).date()
    for y in range(2018, today.year + 1):
        for mth in (3, 6, 9, 12):
            if contracts.expiry(y, mth) >= today:
                continue
            code = contracts.code_for(y, mth)
            try:
                rows = daum.days(code, max_pages=5)
            except Exception as e:  # noqa: BLE001
                out[code] = f"error: {e}"[:200]
                continue
            if not rows:
                out[code] = 0
                continue
            path = os.path.join(ROOT, "history_past", f"{code}.csv")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(COLS)
                for d in reversed(rows):
                    w.writerow([d["date"][:10], d["tradePrice"], d["accTradeVolume"], d["unsettledVolume"],
                                d["foreignSettlement"], d["institutionSettlement"], d["privateSettlement"]])
            out[code] = len(rows)
    return out


def main(mode):
    now = datetime.now(KST)
    if mode == "past":
        res = collect_past()
        _w(os.path.join(ROOT, "runs", f"{now.date()}_past.json"), {"run_at_kst": now.isoformat(timespec="seconds"), "result": res})
        print(json.dumps(res, indent=1))
        return
    today = now.date()
    c = contracts.front_and_next(today)
    log = {"run_at_kst": now.isoformat(timespec="seconds"), "mode": mode, "contracts": c,
           "calendar_trading_day": contracts.is_trading_day(today)}

    snap = daum.snapshot(c["front"]["code"])
    log["snapshot_baseDate"] = snap.get("baseDate")

    if mode == "morning":
        # After the night session the day's investor totals should hold the night session only.
        # Valid only when the snapshot's baseDate is already today (checked again in analyze.py).
        _w(os.path.join(ROOT, "snapshots", f"{today}_morning.json"), snap)
        _w(os.path.join(ROOT, "night", f"{today}.json"), {
            "date": str(today), "collected_at": log["run_at_kst"], "baseDate": snap.get("baseDate"),
            "fields": {k: snap.get(k) for k in ("foreignSettlement", "institutionSettlement", "privateSettlement", "tradePrice", "accTradeVolume")},
            "night_price": snap.get("tradePrice"), "prev_close": snap.get("prevClosingPrice")})
    elif mode == "intraday":
        row = running_today(c["front"]["code"]) or {}
        path = os.path.join(ROOT, "intraday", f"{today}.json")
        cur = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"date": str(today), "points": []}
        cur["points"].append({
            "time": now.strftime("%H:%M"), "baseDate": snap.get("baseDate"), "price": snap.get("tradePrice"),
            "foreign_total": snap.get("foreignSettlement"), "inst_total": snap.get("institutionSettlement"),
            "indiv_total": snap.get("privateSettlement"), "volume": snap.get("accTradeVolume"),
            "oi": row.get("unsettledVolume") if str(row.get("date", ""))[:10] == str(today) else None,
            "kospi200": (snap.get("kospi200") or {}).get("tradePrice")})
        _w(path, cur)
        log["intraday_points"] = len(cur["points"])
    else:  # close / final
        _w(os.path.join(ROOT, "snapshots", f"{today}_{mode}.json"), snap)
        for key in ("front", "next"):
            n, last = save_history(c[key]["code"])
            log[f"{key}_rows"], log[f"{key}_last_date"] = n, last
        log["is_trading_day"] = log.get("front_last_date") == str(today)

    _w(os.path.join(ROOT, "runs", f"{today}_{mode}.json"), log)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "close")
