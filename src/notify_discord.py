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

    fields = [{"name": n["label"], "value": n["value"], "inline": True} for n in r.get("numbers", [])][:9]
    line = lambda t: t["title"] if isinstance(t, dict) else t
    if r.get("insight"):
        fields.insert(0, {"name": "오늘의 핵심", "value": (r["insight"] + (f"\n핵심 질문 · {r['key_question']}" if r.get("key_question") else ""))[:1024], "inline": False})
    for key, name in (("axis1", "시나리오 · 계약은 어디로 (축 1)"), ("axis2", "시나리오 · 거래의 성격 (축 2)")):
        if r.get(key):
            fields.append({"name": name, "value": "\n".join(f"• {x['title']} — {x.get('judgement', '')}" for x in r[key])[:1024], "inline": False})
    if not r.get("axis1") and r.get("interpretation"):
        fields.append({"name": "해석 (추정)", "value": "\n".join(f"• {line(t)}" for t in r["interpretation"])[:1024], "inline": False})
    if r.get("watch"):
        fields.append({"name": "내일 볼 것", "value": "\n".join(f"• {line(t)}" for t in r["watch"])[:1024], "inline": False})

    embed = {
        "title": f"코스피200 선물 브리핑 · {r['date']} ({r.get('status', '')})",
        "description": r.get("headline", "")[:4000],
        "fields": fields,
        "footer": {"text": "자세한 설명과 차트는 첨부한 PDF에 있어요. 해석은 Claude가 쓴 추정이며 투자 조언이 아니에요."},
    }
    payload = {"username": "선물 브리핑", "embeds": [embed]}
    pdf = os.path.join(ROOT, "reports", f"briefing-{r['date']}.pdf")
    boundary = "----futuresbriefing" + str(abs(hash(r["date"])))
    parts = [("payload_json", None, "application/json", json.dumps(payload, ensure_ascii=False).encode("utf-8"))]
    if os.path.exists(pdf):
        parts.append(("files[0]", os.path.basename(pdf), "application/pdf", open(pdf, "rb").read()))
    else:
        print("PDF not found, sending text only:", pdf)
    body = b""
    for name, fname, ctype, data in parts:
        disp = f'form-data; name="{name}"' + (f'; filename="{fname}"' if fname else "")
        body += f"--{boundary}\r\nContent-Disposition: {disp}\r\nContent-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(hook, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "futures-briefing"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            print("discord status", resp.status)
    except urllib.error.HTTPError as e:
        print("discord error", e.code, e.read()[:300])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
