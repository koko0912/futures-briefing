"""Compute daily + accumulated futures metrics and scenario candidates.
Writes data/latest.json and data/daily/<date>.json.

Principles (knowledge/03_flows_oi.md):
- Every contract is one buyer and one seller. Open interest (OI) never tells direction;
  it only tells whether contracts were opened (pairs added) or closed (pairs removed).
- Daum investor numbers are KOSPI200 futures totals over ALL months, so OI is used as
  front + next month total.
- Investor net buying is a change in that group's (bought - sold) balance, not a holding.
  Nobody's holding level is public, so nothing here calls a group or a contract "long" or "short".
- The output is 2-3 scenario candidates with evidence and what would confirm / refute each.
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
NIGHT_FLAT = 300      # |night net| below this = 보합권
REGULAR_FLAT = 1000   # |regular / total net| below this = 보합권
OI_FLAT = 1000        # |total OI change| below this = 거의 그대로
BIG_MOVE = 1.5        # |price change %| at or above this = 큰 움직임
EXPIRY_WEEK = 5


def load(code):
    with open(os.path.join(ROOT, "history", f"{code}.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["close"] = float(r["close"])
        for k in ("volume", "oi", "foreign", "inst", "indiv"):
            r[k] = int(float(r[k]))
    return rows


def s(n):
    return f"{n:+,}".replace("-", "−")


def night_split(day):
    p = os.path.join(ROOT, "night", f"{day}.json")
    if not os.path.exists(p):
        return None
    n = json.load(open(p, encoding="utf-8"))
    if n.get("baseDate") != day or n.get("fields", {}).get("foreignSettlement") is None:
        return None
    f = n["fields"]
    return {"foreign": f["foreignSettlement"], "inst": f.get("institutionSettlement"), "indiv": f.get("privateSettlement"),
            "night_price": n.get("night_price"), "prev_close": n.get("prev_close")}


def scenarios(m):
    """Rule-based scenario candidates from OI features. Returns top 3 by score."""
    c = []
    doi, pct, flat_all = m["oi_total_change"], m["price_pct"], m["flows_all_flat"]
    nxt, frt, dl = m["next_change"], m["front_change"], m["days_left"]
    if doi >= OI_FLAT:
        c.append({"id": "U1", "score": 2 + (abs(pct) >= BIG_MOVE) * 2, "title": "가격이 움직인 방향으로 새 계약이 붙었다",
                  "why": [f"전체 계약 {s(doi)}", f"선물 가격 {pct:+.2f}%"],
                  "if_right": "내일도 가격이 같은 방향으로 가면서 계약이 더 늘어요.",
                  "if_wrong": "내일 가격이 되돌리면서 계약이 다시 줄면, 오늘 늘어난 계약은 짧게 사고판 거래였을 가능성이 커요."})
        if flat_all:
            c.append({"id": "U2", "score": 3, "title": "큰 쏠림 없이 판만 커졌다 (의견이 갈림)",
                      "why": [f"전체 계약 {s(doi)}", "외국인·기관·개인 순매수 모두 ±1,000계약 안"],
                      "if_right": "어느 주체도 한쪽으로 크게 쏠리지 않은 채 계약만 늘어나는 날이 이어져요.",
                      "if_wrong": "내일 한 주체가 ±1,000계약을 넘게 사거나 팔면, 오늘 늘어난 계약을 누가 주도했는지 드러날 수 있어요."})
        share = nxt / doi if doi else 0
        if nxt > 0 and (share >= 0.4 or dl <= 7):
            c.append({"id": "U3", "score": 1 + (share >= 0.4) * 2 + (dl <= EXPIRY_WEEK), "title": "다음 월물로 옮기기 시작했다",
                      "why": [f"다음 월물 계약 {s(nxt)} (전체 증가분의 {share * 100:.0f}%)", f"만기까지 {dl}거래일"],
                      "if_right": "최근월물은 줄고 다음 월물이 늘어나는 날이 이어져요.",
                      "if_wrong": "최근월물이 계속 늘면, 옮기기보다 최근월물에서 새 계약이 생기는 중이에요."})
        if abs(m["foreign"]) >= REGULAR_FLAT:
            c.append({"id": "U5", "score": 2 + (abs(m["foreign"]) >= abs(doi)), "title": "외국인 매매에 맞춰 새 계약이 생겼다",
                      "why": [f"외국인 순매수 {s(m['foreign'])}", f"반대편은 주로 {m['counter']}" if m["counter"] else "반대편 분산", f"전체 계약 {s(doi)}"],
                      "if_right": "내일도 외국인이 같은 방향으로 매매하면서 계약이 늘어요.",
                      "if_wrong": "외국인이 반대로 돌면서 계약이 줄면, 오늘 생긴 계약은 짧게 들고 가는 거래였어요."})
        if m["streak_before"] >= 3:
            c.append({"id": "U4", "score": 2 + (m["streak_before"] >= 4), "title": "며칠간의 정리 흐름이 멈췄다",
                      "why": [f"직전 {m['streak_before']}일 연속 감소 뒤 첫 증가", f"전체 계약 {s(doi)}"],
                      "if_right": "내일도 계약이 늘면 정리 국면이 끝난 쪽으로 볼 수 있어요.",
                      "if_wrong": "내일 다시 줄면 오늘 증가는 하루짜리였을 가능성이 커요."})
    elif doi <= -OI_FLAT:
        if dl <= 7:
            weak_roll = nxt < abs(frt) * 0.3
            c.append({"id": "D1", "score": 2 + weak_roll + (dl <= EXPIRY_WEEK), "title": "만기를 앞두고 정리하는 중이다",
                      "why": [f"만기까지 {dl}거래일", f"최근월물 {s(frt)}, 다음 월물 {s(nxt)}"],
                      "if_right": "만기까지 최근월물 감소가 이어지고 다음 월물은 조금만 늘어요.",
                      "if_wrong": "다음 월물이 최근월물 감소만큼 늘면, 정리보다 옮기기에 가까워요."})
        if nxt > 0 and nxt >= abs(frt) * 0.5:
            c.append({"id": "D2", "score": 3, "title": "다음 월물로 옮기는 중이다",
                      "why": [f"최근월물 {s(frt)}, 다음 월물 {s(nxt)}"],
                      "if_right": "최근월물 감소분 대부분이 다음 월물 증가로 이어져요.",
                      "if_wrong": "다음 월물 증가가 멈추면 옮기기보다 정리가 많은 거예요."})
        ru = m["run_up"]
        if ru and ru["size"] >= 3000 and 0.4 <= abs(m["oi_from_recent_peak"]) / ru["size"] <= 1.6:
            c.append({"id": "D3", "score": 2, "title": "최근 급하게 늘었던 계약이 풀리는 중이다",
                      "why": [f"{ru['from'][5:]}~{ru['to'][5:]} 사이 전체 계약 {s(ru['size'])}",
                              f"그 고점 대비 지금 {s(m['oi_from_recent_peak'])}"],
                      "if_right": "감소가 그 증가분 정도에서 멈춰요.",
                      "if_wrong": "그보다 더 줄면 그 이전부터 있던 계약까지 정리되는 거예요."})
        if abs(pct) >= BIG_MOVE:
            c.append({"id": "D4", "score": 2, "title": "가격이 크게 움직이자 손실 쪽과 이익 쪽이 함께 정리했다",
                      "why": [f"선물 가격 {pct:+.2f}%", f"전체 계약 {s(doi)}"],
                      "if_right": "가격이 안정되면 감소도 잦아들어요.",
                      "if_wrong": "가격이 멈춰도 계속 줄면 가격과 무관한 정리(만기·관망)예요."})
        if abs(m["foreign"]) >= REGULAR_FLAT:
            c.append({"id": "D6", "score": 2 + (abs(m["foreign"]) >= abs(doi)), "title": "외국인 매매와 함께 기존 계약이 정리됐다",
                      "why": [f"외국인 순매수 {s(m['foreign'])}", f"반대편은 주로 {m['counter']}" if m["counter"] else "반대편 분산", f"전체 계약 {s(doi)}",
                              "외국인이 기존 계약을 정리한 건지 새로 잡은 건지는 숫자만으로 구분할 수 없어요"],
                      "if_right": "내일도 외국인이 같은 방향으로 매매하는데 계약이 줄면, 외국인 쪽 정리가 이어지는 거예요.",
                      "if_wrong": "외국인이 같은 방향인데 계약이 늘기 시작하면, 정리가 아니라 새 계약 쪽으로 넘어간 거예요."})
        c.append({"id": "D0", "score": 1, "title": "기존 계약이 정리됐다 (뚜렷한 이유는 숫자에 안 보임)",
                  "why": [f"전체 계약 {s(doi)}", f"선물 가격 {pct:+.2f}%"],
                  "if_right": "특별한 계기 없이 감소가 조금씩 이어져요.",
                  "if_wrong": "다음 날 계약이 다시 늘면 일시적 정리였어요."})
        if flat_all:
            c.append({"id": "D5", "score": 2 + (m["volume_change"] < 0), "title": "큰 주체 없이 양쪽 모두 빠지는 관망이다",
                      "why": ["외국인·기관·개인 순매수 모두 ±1,000계약 안", f"전체 계약 {s(doi)}", f"거래량 전일 대비 {s(m['volume_change'])}"],
                      "if_right": "거래량도 줄고 큰 순매수 없이 계약만 줄어요.",
                      "if_wrong": "한 주체의 큰 순매수가 나오면 관망이 끝난 거예요."})
    else:
        if nxt > 500 and frt < -500:
            c.append({"id": "F2", "score": 3, "title": "옮기기가 서로 상쇄됐다",
                      "why": [f"최근월물 {s(frt)}, 다음 월물 {s(nxt)}", f"전체 계약 {s(doi)}"],
                      "if_right": "전체 계약은 비슷하게 유지되면서 다음 월물 비중만 커져요.",
                      "if_wrong": "전체 계약이 크게 줄면 옮기지 않고 정리하는 쪽이 많아요."})
        c.append({"id": "F1", "score": 2, "title": "새로 생기거나 없어진 계약보다 주인만 바뀌었다",
                  "why": [f"전체 계약 {s(doi)} (거의 그대로)", f"거래량 {m['volume']:,}계약"],
                  "if_right": "계약 수 변화 없이 거래만 많은 날이 이어져요.",
                  "if_wrong": "내일 계약이 크게 늘거나 줄면 방향을 다시 봐야 해요."})
    if doi >= OI_FLAT and len(c) < 2:
        c.append({"id": "U0", "score": 1, "title": "새 계약이 생겼지만 성격은 아직 불분명하다",
                  "why": [f"전체 계약 {s(doi)}", f"선물 가격 {pct:+.2f}%"],
                  "if_right": "며칠 더 지켜봐야 어느 갈래인지 드러나요.",
                  "if_wrong": "내일 바로 계약이 줄면 하루짜리 증가였어요."})
    c.sort(key=lambda x: -x["score"])
    return c[:3]


def intraday_summary(day, final_total_foreign, final_oi, prev_oi, night_foreign):
    p = os.path.join(ROOT, "intraday", f"{day}.json")
    if not os.path.exists(p):
        return None
    pts = [x for x in json.load(open(p, encoding="utf-8")).get("points", []) if x.get("baseDate") == day]
    out = [{"time": x["time"], "price": x.get("price"),
            "foreign_regular": (x["foreign_total"] - night_foreign) if (night_foreign is not None and x.get("foreign_total") is not None) else None,
            "foreign_total": x.get("foreign_total"),
            "oi_change": (x["oi"] - prev_oi) if x.get("oi") is not None else None, "kospi200": x.get("kospi200")} for x in pts]
    last = out[-1] if out else None
    tail = None
    if last and last.get("foreign_total") is not None:
        tail = {"from": last["time"], "foreign_change": final_total_foreign - last["foreign_total"],
                "oi_change": (final_oi - prev_oi - last["oi_change"]) if last.get("oi_change") is not None else None}
    return {"points": out, "after_last_point": tail}


def main(today=None):
    today = today or date.today()
    c = contracts.front_and_next(today)
    front, nxt = load(c["front"]["code"]), load(c["next"]["code"])
    noi = {r["date"]: r["oi"] for r in nxt}
    for r in front:
        r["oi_total"] = r["oi"] + noi.get(r["date"], 0)
    cyc = [r for r in front if r["date"] > c["prev_expiry"]]
    last, prev = front[-1], front[-2]
    day = last["date"]

    night = night_split(day)
    reg = {k: (last[k] - night[k]) if night and night.get(k) is not None else None for k in ("foreign", "inst", "indiv")}
    flows_used = reg if night else {k: last[k] for k in ("foreign", "inst", "indiv")}

    opp = {k: v for k, v in flows_used.items() if k != "foreign" and v and (v > 0) != (flows_used["foreign"] > 0)}
    counter = None
    if opp and flows_used["foreign"]:
        k = max(opp, key=lambda k: abs(opp[k]))
        counter = f"{ {'inst': '기관', 'indiv': '개인'}[k] }({s(opp[k])})"

    def streak(rows, upto):
        n = 0
        for a, b in zip(reversed(rows[:upto - 1]), reversed(rows[1:upto])):
            if b["oi_total"] < a["oi_total"]:
                n += 1
            else:
                break
        return n
    down_streak = streak(front, len(front))
    streak_before = streak(front, len(front) - 1) if last["oi_total"] >= prev["oi_total"] else 0

    # recent run-up: within the last 15 rows, the rise from the low before the peak to the peak
    win = front[-15:]
    pk = max(range(len(win)), key=lambda i: win[i]["oi_total"])
    tr = min(range(pk + 1), key=lambda i: win[i]["oi_total"])
    run_up = {"from": win[tr]["date"], "to": win[pk]["date"], "size": win[pk]["oi_total"] - win[tr]["oi_total"]} if pk > tr else None

    peak = max(cyc, key=lambda r: r["oi_total"])
    flows = [r["foreign"] for r in cyc]
    base = flows[-21:-1]
    z = (flows[-1] - st.mean(base)) / st.pstdev(base) if len(base) > 5 and st.pstdev(base) else None
    days_left = contracts.trading_days_left(date.fromisoformat(day), date.fromisoformat(c["front"]["expiry"]))
    pct = (last["close"] / prev["close"] - 1) * 100
    nxt_last = nxt[-1]
    nxt_prev = next((r for r in reversed(nxt) if r["date"] < nxt_last["date"]), nxt_last)

    feat = {
        "oi_total": last["oi_total"], "oi_total_change": last["oi_total"] - prev["oi_total"],
        "front_change": last["oi"] - prev["oi"], "next_change": nxt_last["oi"] - nxt_prev["oi"],
        "down_streak": down_streak, "streak_before": streak_before,
        "oi_from_recent_peak": last["oi_total"] - win[pk]["oi_total"], "run_up": run_up,
        "price_pct": round(pct, 2), "volume": last["volume"], "volume_change": last["volume"] - prev["volume"],
        "days_left": days_left,
        "foreign": flows_used["foreign"], "counter": counter,
        "flows_all_flat": all(v is not None and abs(v) < REGULAR_FLAT for v in flows_used.values()),
    }
    night_label = None
    if night:
        nf = night["foreign"]
        night_label = "보합권" if abs(nf) < NIGHT_FLAT else ("야간 외국인 순매수" if nf > 0 else "야간 외국인 순매도")

    out = {
        "date": day,
        "contracts": c,
        "days_to_expiry": days_left,
        "expiry_week": days_left <= EXPIRY_WEEK,
        "front": {"close": last["close"], "change": round(last["close"] - prev["close"], 2), "change_pct": round(pct, 2),
                  "volume": last["volume"], "oi": last["oi"], "oi_change": last["oi"] - prev["oi"]},
        "oi_total": {"oi": last["oi_total"], "change": feat["oi_total_change"], "down_streak": down_streak,
                     "cycle_peak": peak["oi_total"], "cycle_peak_date": peak["date"], "from_cycle_peak": last["oi_total"] - peak["oi_total"],
                     "recent_run_up": run_up, "from_recent_peak": feat["oi_from_recent_peak"],
                     "note": "최근월+다음 월물 합계. 투자자별 순매수(전 월물 합계)와 같은 범위. 계약마다 사는 쪽·파는 쪽이 짝이라 방향은 알려주지 않음"},
        "investors_total": {"foreign": last["foreign"], "inst": last["inst"], "indiv": last["indiv"],
                            "note": "코스피200 선물 전 월물 합계, 정규장 + 당일 아침 끝난 야간 (KRX T+1). 순매수는 그 주체의 (산 계약 − 판 계약) 변화이며 보유 잔고가 아님"},
        "investors_night": night,
        "investors_regular": reg if night else None,
        "night_label": night_label,
        "flat_flags": {k: abs(v) < REGULAR_FLAT for k, v in flows_used.items() if v is not None},
        "scale": {"night_flat": NIGHT_FLAT, "regular_flat": REGULAR_FLAT, "oi_flat": OI_FLAT, "foreign_z20": round(z, 2) if z is not None else None},
        "features": feat,
        "scenario_candidates": scenarios(feat),
        "cycle": {"since": c["prev_expiry"], "foreign_net_cum": sum(flows),
                  "note": "직전 만기 다음 날부터 외국인 순매수 합. 그 기간 외국인 (산 계약 − 판 계약)의 변화량이며 보유 잔고가 아님"},
        "flow": {"foreign_5d": sum(flows[-5:]), "foreign_20d": sum(flows[-20:])},
        "rollover": {"next_oi": nxt_last["oi"], "next_oi_change": feat["next_change"],
                     "next_to_front_ratio_pct": round(nxt_last["oi"] / last["oi"] * 100, 2)},
        "intraday": intraday_summary(day, last["foreign"], last["oi"], prev["oi"], night["foreign"] if night else None),
        "recent": [{"date": b["date"], "price_chg": round(b["close"] - a["close"], 2), "oi_total_chg": b["oi_total"] - a["oi_total"],
                    "foreign_total": b["foreign"]} for a, b in zip(front[-7:-1], front[-6:])],
    }
    os.makedirs(os.path.join(ROOT, "daily"), exist_ok=True)
    for path in (os.path.join(ROOT, "latest.json"), os.path.join(ROOT, "daily", f"{day}.json")):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({"date": day, "features": feat, "scenarios": [(x["id"], x["score"], x["title"]) for x in out["scenario_candidates"]]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
