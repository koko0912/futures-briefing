"""Compute daily + accumulated futures-flow metrics and write data/latest.json + data/daily/<date>.json.

Rules follow knowledge/03_flows_oi.md and knowledge/04_expiry_rollover.md.
Investor numbers from Daum are totals = regular session + the night session that ended that morning
(KRX T+1). When a valid morning snapshot exists, the night part is split out.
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
NIGHT_FLAT = 300      # |night foreign| below this = 보합권
REGULAR_FLAT = 1000   # |regular foreign| below this = 보합권
EXPIRY_WEEK = 5       # trading days left <= this = 만기 정리 구간


def load(code):
    with open(os.path.join(ROOT, "history", f"{code}.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["close"] = float(r["close"])
        for k in ("volume", "oi", "foreign", "inst", "indiv"):
            r[k] = int(float(r[k]))
    return rows


def avg_cost(rows):
    """Average cost of the foreign net position, daily close as fill price (approximation)."""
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


def night_split(day):
    """Night-session investor numbers from the morning snapshot, if it belongs to `day`."""
    p = os.path.join(ROOT, "night", f"{day}.json")
    if not os.path.exists(p):
        return None
    n = json.load(open(p, encoding="utf-8"))
    if n.get("baseDate") != day or n.get("fields", {}).get("foreignSettlement") is None:
        return None
    f = n["fields"]
    return {"foreign": f["foreignSettlement"], "inst": f.get("institutionSettlement"), "indiv": f.get("privateSettlement"),
            "night_price": n.get("night_price"), "prev_close": n.get("prev_close")}


def _s(n):
    return f"{n:+,}".replace("-", "−")


def classify(dp, doi, foreign, foreign_cum, days_left, flat=REGULAR_FLAT):
    """Return (label, notes[]) following knowledge/03_flows_oi.md."""
    notes = []
    if days_left <= EXPIRY_WEEK and doi < 0:
        notes.append(f"만기 {days_left}거래일 전: 미결제 감소는 방향 신호보다 만기 정리로 봐요")
        return "만기 정리 구간", notes
    if abs(foreign) < flat:
        notes.append(f"외국인 {_s(foreign)}계약은 보합권(±{flat:,} 미만)")
        return ("신규 포지션 유입(주체 불명확)" if doi > 0 else "포지션 정리(주체 불명확)"), notes
    if doi < 0 and abs(doi) > abs(foreign) * 2:
        notes.append(f"미결제 감소({_s(doi)})가 외국인 순매수({_s(foreign)})의 2배를 넘어 롱·숏 양쪽 정리로 봐요")
        return "롱·숏 양방향 청산 추정", notes
    if foreign < 0 and doi > -abs(foreign) * 0.5 and doi < 0:
        notes.append("외국인 매도량에 비해 미결제 감소가 작아 신규 숏이 섞였을 수 있어요")
        return "외국인 롱 청산 + 신규 숏 혼합 추정", notes
    if foreign > 0 and doi < abs(foreign) * 0.5 and doi > 0:
        notes.append("외국인 매수량에 비해 미결제 증가가 작아 숏 커버가 섞였을 수 있어요")
        return "외국인 숏 커버 + 신규 롱 혼합 추정", notes
    if doi > 0:
        return ("외국인 신규 롱 진입 추정" if foreign > 0 else "외국인 신규 숏 진입 추정"), notes
    if foreign < 0 and foreign_cum > 0:
        return "외국인 롱 차익실현·청산 추정", notes
    if foreign > 0 and foreign_cum < 0:
        return "외국인 숏 커버 추정", notes
    return ("숏 청산 우위" if dp > 0 else "롱 청산 우위"), notes


def intraday_summary(day, final_foreign_regular, final_oi, night_foreign, prev_oi):
    p = os.path.join(ROOT, "intraday", f"{day}.json")
    if not os.path.exists(p):
        return None
    pts = [x for x in json.load(open(p, encoding="utf-8")).get("points", []) if x.get("baseDate") == day]
    out = []
    for x in pts:
        fr = x["foreign_total"] - night_foreign if (night_foreign is not None and x.get("foreign_total") is not None) else None
        out.append({"time": x["time"], "price": x.get("price"), "foreign_regular": fr, "foreign_total": x.get("foreign_total"),
                    "oi_change": (x["oi"] - prev_oi) if x.get("oi") is not None else None, "kospi200": x.get("kospi200")})
    last = out[-1] if out else None
    tail = None
    if last and last.get("foreign_total") is not None:
        tail = {"from": last["time"], "foreign_change": (final_foreign_regular + (night_foreign or 0)) - last["foreign_total"],
                "oi_change": (final_oi - prev_oi - last["oi_change"]) if last.get("oi_change") is not None else None}
    return {"points": out, "after_last_point": tail}


def main(today=None):
    today = today or date.today()
    c = contracts.front_and_next(today)
    front, nxt = load(c["front"]["code"]), load(c["next"]["code"])
    cyc = [r for r in front if r["date"] > c["prev_expiry"]]
    last, prev = front[-1], front[-2]
    day = last["date"]

    night = night_split(day)
    reg = {k: (last[k] - night[k]) if night and night.get(k) is not None else None for k in ("foreign", "inst", "indiv")}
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
    days_left = contracts.trading_days_left(date.fromisoformat(day), date.fromisoformat(c["front"]["expiry"]))
    dp, doi = last["close"] - prev["close"], last["oi"] - prev["oi"]
    f_for_rule = reg["foreign"] if reg["foreign"] is not None else last["foreign"]
    label, notes = classify(dp, doi, f_for_rule, pos, days_left)
    if reg["foreign"] is None:
        notes.append("야간분이 분리되지 않아 정규장+야간 합계로 판정했어요")
    night_label = None
    if night:
        nf = night["foreign"]
        night_label = "보합권" if abs(nf) < NIGHT_FLAT else ("야간 외국인 매수" if nf > 0 else "야간 외국인 매도")
        if reg["foreign"] is not None and abs(nf) >= NIGHT_FLAT and abs(reg["foreign"]) >= 1 and (nf > 0) != (reg["foreign"] > 0):
            notes.append("야간과 정규장의 외국인 방향이 반대: 밤 포지션을 낮에 되돌림")

    nxt_last = nxt[-1]
    nxt_prev = nxt[-2] if len(nxt) > 1 else nxt_last
    out = {
        "date": day,
        "contracts": c,
        "days_to_expiry": days_left,
        "expiry_week": days_left <= EXPIRY_WEEK,
        "front": {"close": last["close"], "change": round(dp, 2), "change_pct": round((last["close"] / prev["close"] - 1) * 100, 2),
                  "volume": last["volume"], "oi": last["oi"], "oi_change": doi},
        "investors_total": {"foreign": last["foreign"], "inst": last["inst"], "indiv": last["indiv"],
                            "note": "정규장 + 당일 아침 끝난 야간 합계 (KRX T+1 기준)"},
        "investors_night": night,
        "investors_regular": reg if night else None,
        "night_label": night_label,
        "reading": label,
        "reading_notes": notes,
        "scale": {"night_flat": NIGHT_FLAT, "regular_flat": REGULAR_FLAT, "foreign_z20": round(z, 2) if z is not None else None},
        "cycle": {"since": c["prev_expiry"], "foreign_cum": pos, "foreign_avg_cost": round(cost, 2),
                  "price_vs_cost_pct": round((last["close"] / cost - 1) * 100, 2) if cost else None,
                  "oi_peak": peak["oi"], "oi_peak_date": peak["date"], "oi_from_peak": last["oi"] - peak["oi"], "oi_down_streak": streak},
        "flow": {"foreign_5d": sum(flows[-5:]), "foreign_20d": sum(flows[-20:])},
        "rollover": {"next_oi": nxt_last["oi"], "next_oi_change": nxt_last["oi"] - nxt_prev["oi"],
                     "next_oi_5d_change": nxt_last["oi"] - nxt[-6]["oi"] if len(nxt) > 5 else None,
                     "next_to_front_ratio_pct": round(nxt_last["oi"] / last["oi"] * 100, 2)},
        "intraday": intraday_summary(day, reg["foreign"] if reg["foreign"] is not None else last["foreign"], last["oi"],
                                     night["foreign"] if night else None, prev["oi"]),
        "recent": [{"date": b["date"], "chg": round(b["close"] - a["close"], 2), "oi_chg": b["oi"] - a["oi"], "foreign_total": b["foreign"]}
                   for a, b in zip(front[-7:-1], front[-6:])],
    }
    os.makedirs(os.path.join(ROOT, "daily"), exist_ok=True)
    for path in (os.path.join(ROOT, "latest.json"), os.path.join(ROOT, "daily", f"{day}.json")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("date", "days_to_expiry", "reading", "reading_notes", "night_label", "investors_regular")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
