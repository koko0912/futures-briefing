"""Daily metrics, statistics and scenario material -> data/latest.json, data/daily/<date>.json.

Principles (knowledge/03, 08):
- Every contract is one buyer + one seller. OI says whether the market as a whole opened or closed
  contracts; it never says who did or in which direction. Investor net buying is a change in that
  group's (bought - sold); holdings are not public. Nothing here says "long" or "short".
- Daum investor numbers are KOSPI200 futures totals over ALL months -> OI total = front + next.
- Data timing (verified 2026-12-03): around 15:50 Daum shows the PROVISIONAL REGULAR session only;
  by ~16:50 it shows FINAL regular + the night session that ended that morning. Night numbers come
  from the 07:30 morning snapshot (data/night).
- Thresholds are statistical: z-score against the same regime (normal days vs the 5-trading-day
  expiry window) with the sample size attached.
- Scenario material is split into two axes: axis 1 = what happens to positions (expiry: close out /
  roll / keep), axis 2 = nature of flows (directional / hedge-arbitrage; needs news, written by the
  Claude task). Evidence items carry a group id so the same underlying flow is not counted twice.
"""
import json
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402
import stats  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
NIGHT_FLAT = 300   # author's rule of thumb for the night session (no night history to compute it)
EXPIRY_WINDOW = stats.EXPIRY_WINDOW


def s(n):
    return f"{n:+,}".replace("-", "−") if n is not None else "확인 불가"


def _j(*p):
    path = os.path.join(ROOT, *p)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def day_status(day):
    """'provisional' if the latest collection for `day` ran before 16:30 KST, else 'final'."""
    runs = [r for r in (_j("runs", f"{day}_close.json"), _j("runs", f"{day}_final.json")) if r]
    if not runs:
        return "final"
    last = max(runs, key=lambda r: r["run_at_kst"])
    t = datetime.fromisoformat(last["run_at_kst"])
    return "provisional" if (t.hour, t.minute) < (16, 30) else "final"


def night_numbers(day, prev=None):
    n = _j("night", f"{day}.json")
    if not n or n.get("baseDate") != day or n.get("fields", {}).get("foreignSettlement") is None:
        return None
    f = n["fields"]
    # Stale guard (2026-12-04): Daum can flip baseDate to today before replacing the numbers, so the
    # morning snapshot may still hold the previous day's final totals. Reject an exact match.
    if prev and all(f.get(a) == prev.get(b) for a, b in (("foreignSettlement", "foreign"),
                                                          ("institutionSettlement", "inst"), ("privateSettlement", "indiv"))):
        return None
    return {"foreign": f["foreignSettlement"], "inst": f.get("institutionSettlement"), "indiv": f.get("privateSettlement"),
            "night_price": n.get("night_price"), "source": "07:30 아침 수집"}


def rank(x, group):
    if x is None or not group or group.get("n", 0) < 5 or not group.get("std"):
        return {"z": None, "n": group.get("n", 0) if group else 0}
    return {"z": round((x - group["mean"]) / group["std"], 2), "n": group["n"]}


def size_label(z):
    if z is None:
        return "비교 불가"
    a = abs(z)
    return "평소 범위" if a < 0.5 else ("평소보다 큼" if a < 1.5 else "이례적으로 큼")


def main(today=None):
    series = stats.build_series()
    last, prev = series[-1], series[-2]
    day = last["date"]
    c = contracts.front_and_next(date.fromisoformat(day))
    days_left = last["days_left"]
    regime = "expiry_window" if 1 <= days_left <= EXPIRY_WINDOW else "normal"
    base = stats.baseline(series, upto=day)
    stat_regime = regime if base[regime]["foreign"].get("n", 0) >= 20 else "normal"
    grp = base[stat_regime]

    # ---- investors: timing-aware ----
    status = day_status(day)
    night = night_numbers(day, prev)
    raw = {k: last[k] for k in ("foreign", "inst", "indiv")}
    if status == "provisional":
        regular = raw
        total = {k: raw[k] + night[k] for k in raw} if night else None
        timing = "정규장 잠정(15:50 무렵), 야간 미포함"
    else:
        total = raw
        regular = {k: raw[k] - night[k] for k in raw} if night else None
        timing = "정규장 확정 + 당일 아침 끝난 야간 합계"
    comparable_foreign = total["foreign"] if total else None  # history rows are final totals
    fz = rank(comparable_foreign, grp["foreign"])

    # ---- OI ----
    doi = last.get("oi_total_chg")
    dfront, dnext = last.get("oi_front_chg"), last.get("oi_next_chg")
    oz = rank(doi, grp["oi_total_chg"])
    cyc = [r for r in series if r["front_expiry"] == last["front_expiry"]]
    peak = max(cyc, key=lambda r: r["oi_total"])
    down = 0
    for a, b in zip(reversed(cyc[:-1]), reversed(cyc[1:])):
        if b["oi_total"] < a["oi_total"]:
            down += 1
        else:
            break
    down_before = 0
    if (doi or 0) > 0:
        for a, b in zip(reversed(cyc[:-2]), reversed(cyc[1:-1])):
            if b["oi_total"] < a["oi_total"]:
                down_before += 1
            else:
                break
    win = cyc[-15:]
    pk = max(range(len(win)), key=lambda i: win[i]["oi_total"])
    tr = min(range(pk + 1), key=lambda i: win[i]["oi_total"])
    run_up = {"from": win[tr]["date"], "to": win[pk]["date"], "size": win[pk]["oi_total"] - win[tr]["oi_total"]} if pk > tr else None

    # ---- expiry comparison: same days-left in completed cycles ----
    patterns = [e for e in stats.expiry_patterns(series) if e["path"] and len(e["path"]) > 1]
    same_d = []
    for e in patterns:
        row = next((p for p in e["path"] if p["d"] == days_left), None)
        if row:
            same_d.append({"expiry": e["expiry"], **row})
    bench = {}
    for d in range(1, 8):
        rows = [p for e in patterns for p in e["path"] if p["d"] == d]
        if rows:
            bench[d] = {"next_ratio_pct": [p["next_ratio_pct"] for p in rows], "front_chg": [p["oi_front_chg"] for p in rows],
                        "next_chg": [p["oi_next_chg"] for p in rows]}
    ratio = round(last["oi_next"] / last["oi_front"] * 100, 2) if last["oi_front"] else None

    flows = [r["foreign"] for r in cyc]
    pct = last.get("price_pct")
    feat = {
        "days_left": days_left, "regime": regime, "price_pct": round(pct, 2) if pct is not None else None,
        "oi_total": last["oi_total"], "oi_total_chg": doi, "oi_front_chg": dfront, "oi_next_chg": dnext,
        "oi_total_chg_z": oz["z"], "oi_size": size_label(oz["z"]), "oi_down_streak": down, "oi_down_streak_before_today": down_before,
        "oi_from_cycle_peak": last["oi_total"] - peak["oi_total"], "run_up": run_up,
        "oi_from_recent_peak": last["oi_total"] - win[pk]["oi_total"],
        "next_to_front_ratio_pct": ratio, "volume": last["volume"], "volume_chg": last["volume"] - prev["volume"],
        "foreign_comparable": comparable_foreign, "foreign_z": fz["z"], "foreign_size": size_label(fz["z"]),
    }

    # ---- axis 1 candidates (position path), evidence grouped ----
    if days_left <= 7:
        hist_front = [p.get("oi_front_chg") for p in same_d]
        front_up_unusual = (dfront or 0) > 0 and bool(hist_front) and all((h or 0) < 0 for h in hist_front)
        axis1 = [
            {"id": "P1", "title": "이번 월물에서 정리하고 끝난다",
             "support": [{"g": "front_oi", "t": f"12월물 미결제 {s(dfront)}"} if (dfront or 0) < 0 else None,
                         {"g": "history", "t": f"지난 만기 같은 시점 최근월 변화 {', '.join(s(h) for h in hist_front)}"} if hist_front and all((h or 0) < 0 for h in hist_front) else None],
             "against": [{"g": "front_oi", "t": f"오늘 12월물 미결제 {s(dfront)} 증가"} if (dfront or 0) > 0 else None]},
            {"id": "P2", "title": "다음 월물로 옮긴다 (이월)",
             "support": [{"g": "next_oi", "t": f"다음 월물 미결제 {s(dnext)}, 비율 {ratio}%"} if (dnext or 0) > 0 else None,
                         {"g": "history", "t": "지난 만기들은 3거래일 전부터 다음 월물이 하루 2.5만~4.4만 계약씩 늘었음"} if patterns else None],
             "against": [{"g": "next_oi", "t": f"다음 월물 비율 {ratio}% (지난 만기 같은 시점 {', '.join(str(p['next_ratio_pct']) for p in same_d)}%)"} if same_d and ratio is not None and ratio <= max(p["next_ratio_pct"] or 0 for p in same_d) else None]},
            {"id": "P3", "title": "만기 직전 최근월물에 새로 생긴 계약이 이어진다",
             "support": [{"g": "front_oi", "t": f"12월물 미결제 {s(dfront)} 증가"} if (dfront or 0) > 0 else None,
                         {"g": "history", "t": "지난 만기 같은 시점에는 최근월물이 늘어난 적이 없음 (이례적)"} if front_up_unusual else None],
             "against": [{"g": "front_oi", "t": f"12월물 미결제 {s(dfront)}"} if (dfront or 0) <= 0 else None]},
        ]
    else:
        axis1 = [
            {"id": "A", "title": "계약이 계속 쌓인다",
             "support": [{"g": "oi_today", "t": f"전체 미결제 {s(doi)} ({feat['oi_size']})"} if (doi or 0) > 0 else None],
             "against": [{"g": "oi_today", "t": f"전체 미결제 {s(doi)}"} if (doi or 0) < 0 else None]},
            {"id": "B", "title": "쌓였던 계약이 풀린다",
             "support": [{"g": "oi_today", "t": f"전체 미결제 {s(doi)}, {down}일 연속 감소"} if (doi or 0) < 0 else None,
                         {"g": "run_up", "t": f"최근 급증분 {s(run_up['size'])} 중 고점 대비 {s(feat['oi_from_recent_peak'])}"} if run_up and feat["oi_from_recent_peak"] < 0 else None],
             "against": [{"g": "oi_today", "t": f"전체 미결제 {s(doi)}"} if (doi or 0) > 0 else None]},
            {"id": "E", "title": "큰 변화 없이 관망한다",
             "support": [{"g": "oi_today", "t": f"전체 미결제 변화가 평소 범위 (z {oz['z']})"} if oz["z"] is not None and abs(oz["z"]) < 0.5 else None],
             "against": []},
        ]
    for a in axis1:
        a["support"] = [x for x in a["support"] if x]
        a["against"] = [x for x in a["against"] if x]
        a["independent_support"] = len({x["g"] for x in a["support"]})
        a["independent_against"] = len({x["g"] for x in a["against"]})

    unknowns = ["어느 주체가 새로 계약을 맺었는지, 정리했는지 (투자자별 미결제약정 비공개)",
                "월물별 투자자 순매수 (무료 데이터는 전 월물 합계뿐)"]
    if not night:
        unknowns.append("오늘 야간 투자자별 순매수 (아침 수집 없음 또는 전날 값이 그대로 남아 있어 제외)")
    if not _j("intraday", f"{day}.json"):
        unknowns.append("장중 시간대별 흐름 (장중 수집 없음)")

    out = {
        "date": day, "contracts": c, "days_to_expiry": days_left, "expiry_week": days_left <= EXPIRY_WINDOW,
        "front": {"close": last["close"], "change": round(last["close"] - prev["close"], 2), "change_pct": feat["price_pct"],
                  "volume": last["volume"], "oi": last["oi_front"], "oi_change": dfront},
        "oi_total": {"oi": last["oi_total"], "change": doi, "front_change": dfront, "next_change": dnext, "down_streak": down,
                     "cycle_peak": peak["oi_total"], "cycle_peak_date": peak["date"], "from_cycle_peak": feat["oi_from_cycle_peak"],
                     "recent_run_up": run_up, "from_recent_peak": feat["oi_from_recent_peak"]},
        "investors": {"status": status, "timing": timing, "raw_daum": raw, "regular": regular, "night": night, "total": total,
                      "night_flat_rule": f"야간 ±{NIGHT_FLAT}계약 미만은 작성자 경험상 보합권",
                      "others_note": "외국인·기관·개인 합이 0이 아닌 차이는 기타법인 등 빠진 주체 몫"},
        "investors_total": {"foreign": raw["foreign"], "inst": raw["inst"], "indiv": raw["indiv"], "note": timing},
        "stats": {"regime": regime, "sample_range": base["range"], "foreign": {**fz, "size": feat["foreign_size"]},
                  "oi_total_chg": {**oz, "size": feat["oi_size"]},
                  "baseline_used": stat_regime,
                  "method": (f"오늘 값을 {'만기 5거래일 구간' if stat_regime == 'expiry_window' else '평상시'} 과거 일별 값({base['range'][0]}~, {grp['foreign'].get('n')}일)의 평균·표준편차와 비교한 z. |z|<0.5 평소 범위, 0.5~1.5 평소보다 큼, 1.5 이상 이례적"
                             + (" (만기 구간 표본이 20일 미만이라 평상시 기준을 씀)" if stat_regime != regime else "")),
                  "group": grp},
        "expiry_compare": {"today": {"d": days_left, "front_chg": dfront, "next_chg": dnext, "total_chg": doi, "next_ratio_pct": ratio},
                           "same_point_past": same_d, "benchmarks_by_d": bench,
                           "note": f"비교 가능한 지난 만기 {len(patterns)}번 (표본 작음, '몇 번 중 몇 번'으로만 쓴다)"},
        "features": feat, "axis1_candidates": axis1, "unknowns": unknowns,
        "cycle": {"since": c["prev_expiry"], "foreign_net_cum": sum(flows),
                  "note": "직전 만기 다음 날부터 외국인 순매수 합(그 기간 산 계약 − 판 계약의 변화량, 보유 잔고 아님)"},
        "flow": {"foreign_5d": sum(flows[-5:]), "foreign_20d": sum(flows[-20:])},
        "rollover": {"next_oi": last["oi_next"], "next_oi_change": dnext, "next_to_front_ratio_pct": ratio},
        "recent": [{"date": r["date"], "price_pct": round(r["price_pct"], 2) if r.get("price_pct") is not None else None,
                    "oi_total_chg": r.get("oi_total_chg"), "foreign_total": r["foreign"]} for r in cyc[-6:]],
        "intraday": _j("intraday", f"{day}.json"),
    }
    os.makedirs(os.path.join(ROOT, "daily"), exist_ok=True)
    for path in (os.path.join(ROOT, "latest.json"), os.path.join(ROOT, "daily", f"{day}.json")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"date": day, "status": status, "investors": out["investors"], "features": feat,
                      "axis1": [(a["id"], a["title"], a["independent_support"], a["independent_against"]) for a in axis1],
                      "same_point_past": same_d, "stats": {k: out["stats"][k] for k in ("foreign", "oi_total_chg")}},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
