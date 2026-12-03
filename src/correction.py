"""Evening check (~18:30 KST): provisional numbers in the 16:00 report vs final numbers.

Timing (verified 2026-12-03): the 15:50 collection holds the PROVISIONAL REGULAR session only;
the evening collection holds FINAL regular + the night session that ended that morning.
- With the morning night snapshot: final regular = final total - night, compared with provisional regular.
- Without it: the two cannot be separated, so the message says so and shows both numbers.
A Discord message is sent only when the regular-session foreign figure moved by >= 200 contracts,
or (no night data) when the evening total differs from the 15:50 number by >= 200.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
THRESHOLD = 200
KST = timezone(timedelta(hours=9))


def _j(*p):
    path = os.path.join(ROOT, *p)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def s(n):
    return f"{n:+,}".replace("-", "−")


def main():
    today = datetime.now(KST).date().isoformat()
    rep, a, b = _j("reports", "latest.json"), _j("data", "snapshots", f"{today}_close.json"), _j("data", "snapshots", f"{today}_final.json")
    run = _j("data", "runs", f"{today}_close.json")
    if not rep or rep.get("date") != today or not a or not b or not run:
        print("nothing to compare for", today)
        return 0
    t = datetime.fromisoformat(run["run_at_kst"])
    if (t.hour, t.minute) >= (16, 30):
        print("close snapshot was already final; skip")
        return 0
    prov, fin = a.get("foreignSettlement"), b.get("foreignSettlement")
    night = _j("data", "night", f"{today}.json")
    nf = night["fields"]["foreignSettlement"] if night and night.get("baseDate") == today else None
    lines = []
    if nf is not None:
        fin_reg = fin - nf
        if abs(fin_reg - prov) < THRESHOLD:
            print("regular-session foreign moved less than threshold")
            return 0
        lines.append(f"정규장 외국인: 16시 잠정 {s(prov)} → 확정 **{s(fin_reg)}계약**")
        lines.append(f"야간 외국인 {s(nf)} 포함 하루 합계: {s(fin)}계약")
    else:
        if abs(fin - prov) < THRESHOLD:
            print("difference below threshold")
            return 0
        lines.append(f"외국인: 16시 정규장 잠정 {s(prov)} → 저녁 확정 합계(정규장 확정 + 야간) **{s(fin)}계약**")
        lines.append("아침 야간 수집값이 없어 정규장 확정치만 따로 계산하지 못했어요.")
    if a.get("tradePrice") != b.get("tradePrice"):
        lines.append(f"선물 종가: {a.get('tradePrice'):,.2f} → **{b.get('tradePrice'):,.2f}**")
    hook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not hook:
        print("DISCORD_WEBHOOK not set")
        return 1
    msg = {"username": "선물 브리핑", "content": f"**{today} 확정치 안내** (18:30)\n" + "\n".join(f"• {x}" for x in lines)
           + "\n16시 보고서의 외국인 숫자는 장 마감 직후 잠정치였어요. 시나리오의 확인 신호는 이 숫자로 다시 봐 주세요."}
    req = urllib.request.Request(hook, data=json.dumps(msg).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "futures-briefing"})
    with urllib.request.urlopen(req, timeout=20) as r:
        print("sent", r.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
