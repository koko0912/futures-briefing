"""Continuous front-month series and statistical baselines.

- Builds a daily series where each date uses the nearest unexpired quarterly contract (front)
  and the one after it (next), from data/history and data/history_past.
- Investor numbers are product totals (same in every month file), OI total = front + next.
- Baselines: mean / std / percentiles of daily values, split into normal days and the
  expiry window (5 trading days or fewer before front expiry), plus per-expiry patterns.

Small sample warning: Daum keeps only recently expired contracts (2026-03, 06, 09 at the time
of writing), so the expiry-window sample is a few cycles. Every output carries its sample size.
usage: python src/stats.py   -> data/stats/baseline.json
"""
import csv
import glob
import json
import os
import statistics as st
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
EXPIRY_WINDOW = 5


def _load(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        out[r["date"]] = {"close": float(r["close"]), "volume": int(float(r["volume"])), "oi": int(float(r["oi"])),
                          "foreign": int(float(r["foreign"])), "inst": int(float(r["inst"])), "indiv": int(float(r["indiv"]))}
    return out


def _code_month(code):
    # KR4 A01 Y M 000 C  -> year digit at [6], month char at [7]
    yd, mc = code[6], code[7]
    month = {"3": 3, "6": 6, "9": 9, "C": 12}[mc]
    year = 2020 + int(yd) if int(yd) <= 9 else None
    if year < 2024:  # digit wraps every 10 years; contracts here are 2024+
        year += 10
    return year, month


def load_all():
    files = glob.glob(os.path.join(ROOT, "history", "*.csv")) + glob.glob(os.path.join(ROOT, "history_past", "*.csv"))
    by_exp = {}
    for p in files:
        code = os.path.basename(p)[:-4]
        y, m = _code_month(code)
        by_exp[contracts.expiry(y, m).isoformat()] = _load(p)
    return dict(sorted(by_exp.items()))


def build_series():
    """List of dicts per trading date: date, front_expiry, close, volume, oi_front, oi_next, oi_total, investors, days_left."""
    by_exp = load_all()
    exps = list(by_exp)
    dates = sorted({d for rows in by_exp.values() for d in rows})
    out = []
    for d in dates:
        fe = next((e for e in exps if e >= d), None)
        if fe is None:
            continue
        i = exps.index(fe)
        if i + 1 >= len(exps) or d not in by_exp[fe]:
            continue
        ne = exps[i + 1]
        f, n = by_exp[fe][d], by_exp[ne].get(d, {"oi": 0})
        # require that the previous front contract is also known (otherwise the early part of this
        # contract's life is mixed with an unknown front)
        if i > 0 and exps[i - 1] < d <= exps[i - 1]:
            pass
        out.append({"date": d, "front_expiry": fe, "close": f["close"], "volume": f["volume"],
                    "oi_front": f["oi"], "oi_next": n["oi"], "oi_total": f["oi"] + n["oi"],
                    "foreign": f["foreign"], "inst": f["inst"], "indiv": f["indiv"],
                    "days_left": contracts.trading_days_left(date.fromisoformat(d), date.fromisoformat(fe))})
    # keep only the stretch where the front contract was the true front (after the previous expiry we hold)
    first_exp = exps[0]
    out = [r for r in out if r["front_expiry"] != first_exp or True]
    for a, b in zip(out, out[1:]):
        same = a["front_expiry"] == b["front_expiry"]
        b["oi_front_chg"] = b["oi_front"] - a["oi_front"] if same else None
        b["oi_next_chg"] = b["oi_next"] - a["oi_next"] if same else None
        b["oi_total_chg"] = b["oi_total"] - a["oi_total"] if a["front_expiry"] == b["front_expiry"] else None
        b["price_pct"] = (b["close"] / a["close"] - 1) * 100 if a["front_expiry"] == b["front_expiry"] else None
    return out


def _desc(vals):
    vals = [v for v in vals if v is not None]
    if len(vals) < 5:
        return {"n": len(vals)}
    q = st.quantiles(vals, n=20)  # 5% steps
    return {"n": len(vals), "mean": round(st.mean(vals), 1), "std": round(st.pstdev(vals), 1),
            "p10": round(q[1], 1), "p25": round(q[4], 1), "p50": round(q[9], 1), "p75": round(q[14], 1), "p90": round(q[17], 1)}


def percentile_of(x, vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    return round(sum(v <= x for v in vals) / len(vals) * 100)


def contiguous(series):
    """Rows from the first date at which the front contract of the series is the true front
    (i.e. the previous quarterly contract is in our files or already expired before the data start)."""
    exps = sorted({r["front_expiry"] for r in series})
    by_exp = load_all()
    known = list(by_exp)
    out = []
    for r in series:
        i = known.index(r["front_expiry"])
        prev_exp = known[i - 1] if i > 0 else None
        if prev_exp is None or r["date"] > prev_exp:
            out.append(r)
    return [r for r in out if r["date"] >= _start(known)]


def _start(known):
    # the earliest date from which consecutive fronts are covered: day after the earliest known expiry
    return known[0] if known else "0000"


def baseline(series, upto=None):
    s = [r for r in contiguous(series) if (upto is None or r["date"] < upto)]
    norm = [r for r in s if r["days_left"] > EXPIRY_WINDOW]
    exp = [r for r in s if 1 <= r["days_left"] <= EXPIRY_WINDOW]  # expiry day itself excluded
    keys = ("foreign", "inst", "indiv", "oi_total_chg", "price_pct")
    res = {"range": [s[0]["date"], s[-1]["date"]] if s else None,
           "normal": {k: _desc([r.get(k) for r in norm]) for k in keys},
           "expiry_window": {k: _desc([r.get(k) for r in exp]) for k in keys}}
    res["normal"]["abs_price_pct"] = _desc([abs(r["price_pct"]) for r in norm if r.get("price_pct") is not None])
    return res


def expiry_patterns(series):
    """Per completed expiry: OI-total path from D-7 to D-0, next/front ratio by days left, and
    whether an OI-total increase at D-5..D-3 was followed by a decrease within the next 1-3 days."""
    s = contiguous(series)
    out = []
    for fe in sorted({r["front_expiry"] for r in s}):
        rows = [r for r in s if r["front_expiry"] == fe]
        if not rows or rows[-1]["days_left"] != 0:
            continue  # not completed
        tail = [r for r in rows if r["days_left"] <= 7]
        path = [{"d": r["days_left"], "date": r["date"], "oi_total_chg": r.get("oi_total_chg"),
                 "oi_front_chg": r.get("oi_front_chg"), "oi_next_chg": r.get("oi_next_chg"),
                 "next_ratio_pct": round(r["oi_next"] / r["oi_front"] * 100, 1) if r["oi_front"] else None,
                 "foreign": r["foreign"]} for r in tail]
        events = []
        for j, r in enumerate(tail):
            if 3 <= r["days_left"] <= 6 and (r.get("oi_total_chg") or 0) > 0:
                nxt = [x for x in tail[j + 1:j + 4] if x["days_left"] >= 1]
                events.append({"date": r["date"], "d": r["days_left"], "oi_up": r["oi_total_chg"],
                               "front_chg": r.get("oi_front_chg"), "next_chg": r.get("oi_next_chg"),
                               "next_1to3_front": sum((x.get("oi_front_chg") or 0) for x in nxt),
                               "next_1to3_sum": sum((x.get("oi_total_chg") or 0) for x in nxt),
                               "reversed": sum((x.get("oi_total_chg") or 0) for x in nxt) < 0})
        out.append({"expiry": fe, "path": path, "late_increase_events": events})
    return out


def main():
    series = build_series()
    res = {"generated_from": sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "history*", "*.csv"))),
           "baseline": baseline(series), "expiry_patterns": expiry_patterns(series),
           "note": "표본: 다음 금융에 남아 있는 계약만 사용. 만기 구간 통계는 표본이 작으니 '몇 번 중 몇 번'으로만 쓴다."}
    os.makedirs(os.path.join(ROOT, "stats"), exist_ok=True)
    with open(os.path.join(ROOT, "stats", "baseline.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    b = res["baseline"]
    print("range", b["range"])
    for k in ("foreign", "oi_total_chg", "price_pct"):
        print(k, "normal", b["normal"][k], "\n   expiry", b["expiry_window"][k])
    for e in res["expiry_patterns"]:
        print(e["expiry"], [(p["d"], p["oi_total_chg"], p["next_ratio_pct"]) for p in e["path"]], e["late_increase_events"])


if __name__ == "__main__":
    main()
