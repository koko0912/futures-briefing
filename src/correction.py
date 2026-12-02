"""Evening correction (~18:30 KST).

Compares the 15:50 snapshot the report was built from (data/snapshots/<date>_close.json)
with the final re-collection (data/snapshots/<date>_final.json). If the foreign total moved by
>= 200 contracts, or the close / OI changed, a short correction is posted to Discord.
Only runs when a report for that date was actually sent (reports/latest.json date matches).
"""
import csv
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


def main():
    today = datetime.now(KST).date().isoformat()
    rep, a, b = _j("reports", "latest.json"), _j("data", "snapshots", f"{today}_close.json"), _j("data", "snapshots", f"{today}_final.json")
    if not rep or rep.get("date") != today or not a or not b:
        print("nothing to compare for", today)
        return 0
    diffs = []
    fa, fb = a.get("foreignSettlement"), b.get("foreignSettlement")
    if fa is not None and fb is not None and abs(fb - fa) >= THRESHOLD:
        diffs.append(f"외국인 선물 순매수(정규+야간 합계): {fa:+,} → **{fb:+,}계약**")
    if a.get("tradePrice") != b.get("tradePrice"):
        diffs.append(f"선물 종가: {a.get('tradePrice'):,.2f} → **{b.get('tradePrice'):,.2f}**")
    fin = _j("data", "latest.json")
    sent_oi = rep.get("basis_numbers", {}).get("oi")
    if fin and sent_oi and fin["front"]["oi"] != sent_oi:
        diffs.append(f"미결제약정: {sent_oi:,} → **{fin['front']['oi']:,}계약**")
    if not diffs:
        print("final numbers match the report")
        return 0
    hook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not hook:
        print("DISCORD_WEBHOOK not set")
        return 1
    msg = {"username": "선물 브리핑", "content": f"**{today} 브리핑 정정** (18:30 최종 집계)\n" + "\n".join(f"• {d}" for d in diffs)
           + "\n16시 보고서는 장 마감 직후 잠정치였어요. 해석은 이 숫자 기준으로 다시 봐주세요."}
    req = urllib.request.Request(hook, data=json.dumps(msg).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "futures-briefing"})
    with urllib.request.urlopen(req, timeout=20) as r:
        print("correction sent", r.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
