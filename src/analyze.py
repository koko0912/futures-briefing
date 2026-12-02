"""Compute daily + accumulated futures-flow metrics from data/history and write data/latest.json.

All investor numbers are KOSPI200-futures totals (all months) of regular session + the night
session that ended that morning. Regular-only = total - night (when a morning snapshot exists).
"""
import csv
import json
import os
import statistics as st
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "data")


def load(code):
    path = os.path.join(ROOT, "history", f"{code}.csv")
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("close",):
            r[k] = float(r[k])
        for k in ("volume", "oi", "foreign", "inst", "indiv"):
            r[k] = int(float(r[k]))
    return rows


def avg_cost(rows):
    """Average-cost of foreign net position, using daily close as fill price (approximation)."""
    pos, cost = 0, 0.0
    for r in rows:
        f, p = r["foreign"], r["close"]
        if (pos >= 0 and f > 0) or (pos <= 0 and f < 0):
            cost = (cost * abs(pos) + p * abs(f)) / (abs(pos) + abs(f))
            pos += f
        else:
            new = pos + f
            if (pos > 0 > new) or (pos < 0 < new):
                cost = p
            pos = new
    return pos, cost


def classify(dp, doi, foreign, foreign_cum):
    """Actor-aware reading of price x OI x foreign flow."""
    if doi > 0:
        if foreign > 0:
            return "외국인 신규 롱 진입 추정"
        return "외국인 신규 숏 진입 추정" if foreign < 0 else "신규 포지션 유입(주체 불명확)"
    # OI falling = positions closing
    if foreign < 0 and foreign_cum > 0:
        return "외국인 롱 차익실현/청산 추정"
    if foreign > 0 and foreign_cum < 0:
        return "외국인 숏 커버(청산) 추정"
    return "숏 청산 우위" if dp > 0 else "롱 청산 우위"


def main(today=None):
    today = today or date.today()
    c = contracts.front_and_next(today)
    front, nxt = load(c["front"]["code"]), load(c["next"]["code"])
    cyc = [r for r in front if r["date"] > c["prev_expiry"]]
    last, prev = front[-1], front[-2]

    pos, cost = avg_cost(cyc)
    peak = max(cyc, key=lambda r: r["oi"])
    streak = 0
    for a, b in zip(reversed(front[:-1]), reversed(front[1:])):
        if b["oi"] < a["oi"]:
            streak += 1
        else:
            break
    flows = [r["foreign"] for r in cyc]
    base = flows[-21:-1]
    z = (flows[-1] - st.mean(base)) / st.pstdev(base) if len(base) > 5 and st.pstdev(base) else None

    night_path = os.path.join(ROOT, "night", f"{last['date']}.json")
    night = json.load(open(night_path, encoding="utf-8")) if os.path.exists(night_path) else None

    out = {
        "date": last["date"],
        "contracts": c,
        "front": {
            "close": last["close"], "change": round(last["close"] - prev["close"], 2),
            "change_pct": round((last["close"] / prev["close"] - 1) * 100, 2),
            "volume": last["volume"], "oi": last["oi"], "oi_change": last["oi"] - prev["oi"],
        },
        "investors_total": {"foreign": last["foreign"], "inst": last["inst"], "indiv": last["indiv"],
                            "note": "정규장 + 당일 아침 끝난 야간 합산 (KRX T+1 기준)"},
        "night_snapshot": night,
        "reading": classify(last["close"] - prev["close"], last["oi"] - prev["oi"], last["foreign"], pos),
        "cycle": {
            "since": c["prev_expiry"], "foreign_cum": pos, "foreign_avg_cost": round(cost, 2),
            "price_vs_cost_pct": round((last["close"] / cost - 1) * 100, 2) if cost else None,
            "oi_peak": peak["oi"], "oi_peak_date": peak["date"], "oi_from_peak": last["oi"] - peak["oi"],
            "oi_down_streak": streak,
        },
        "flow": {"foreign_5d": sum(flows[-5:]), "foreign_20d": sum(flows[-20:]),
                 "foreign_z20": round(z, 2) if z is not None else None},
        "rollover": {"next_oi": nxt[-1]["oi"], "next_oi_5d_change": nxt[-1]["oi"] - nxt[-6]["oi"] if len(nxt) > 5 else None,
                     "next_to_front_ratio_pct": round(nxt[-1]["oi"] / last["oi"] * 100, 2)},
        "recent": [
            {"date": b["date"], "chg": round(b["close"] - a["close"], 2), "oi_chg": b["oi"] - a["oi"],
             "foreign": b["foreign"]}
            for a, b in zip(front[-7:-1], front[-6:])
        ],
    }
    os.makedirs(os.path.join(ROOT, "daily"), exist_ok=True)
    for path in (os.path.join(ROOT, "latest.json"), os.path.join(ROOT, "daily", f"{last['date']}.json")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
