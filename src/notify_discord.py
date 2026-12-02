"""Send reports/latest.json to a Discord channel through a webhook.

The webhook URL comes from the DISCORD_WEBHOOK secret and is never printed.
reports/latest.json is written by the Claude scheduled task:
{
  "date": "2026-12-02", "status": "잠정" | "최종" | "테스트",
  "headline": "한 줄 요약",
  "numbers": [{"label": "...", "value": "..."}],
  "interpretation": ["...", "..."],
  "watch": ["...", "..."],
  "url": "https://claude.ai/artifact/..."
}
"""
import json
import os
import sys
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), "..")


def main():
    hook = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not hook:
        print("DISCORD_WEBHOOK secret is not set; nothing sent.")
        return 1
    path = os.path.join(ROOT, "reports", "latest.json")
    r = json.load(open(path, encoding="utf-8"))

    fields = [{"name": n["label"], "value": n["value"], "inline": True} for n in r.get("numbers", [])][:12]
    if r.get("interpretation"):
        fields.append({"name": "해석 (추정)", "value": "\n".join(f"• {t}" for t in r["interpretation"])[:1024], "inline": False})
    if r.get("watch"):
        fields.append({"name": "내일 볼 것", "value": "\n".join(f"• {t}" for t in r["watch"])[:1024], "inline": False})

    embed = {
        "title": f"코스피200 선물 브리핑 · {r['date']} ({r.get('status', '')})",
        "description": r.get("headline", "")[:4000],
        "fields": fields,
        "footer": {"text": "1부 숫자는 데이터 계산값, 해석은 Claude가 쓴 추정이에요. 투자 조언이 아니에요."},
    }
    if r.get("url", "").startswith("https://"):
        embed["url"] = r["url"]
    payload = {"username": "선물 브리핑", "embeds": [embed]}
    if r.get("url", "").startswith("https://"):
        payload["content"] = f"전체 보고서(차트 포함): {r['url']}"

    req = urllib.request.Request(hook, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "futures-briefing"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print("discord status", resp.status)
    except urllib.error.HTTPError as e:
        print("discord error", e.code, e.read()[:300])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
