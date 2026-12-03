"""Build the daily briefing PDF (charts + beginner-friendly text) from data/ and reports/latest.json.

Numbers in Part 1 come only from data files. reports/latest.json (written by the Claude scheduled
task) supplies the headline, interpretation, watch list, spot-market numbers from news, and, when the
morning snapshot is missing, the night-session investor split.
Output: reports/briefing-YYYY-MM-DD.pdf
"""
import csv
import html
import io
import base64
import json
import os
import sys
from datetime import date, datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib import font_manager
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
D = lambda *p: os.path.join(ROOT, *p)

# ---------- fonts & colours ----------
for f in font_manager.findSystemFonts():
    if "NotoSansCJK" in f or "NotoSansKR" in f:
        font_manager.fontManager.addfont(f)
KFONT = next((n for n in ("Noto Sans CJK KR", "Noto Sans KR") if any(n == x.name for x in font_manager.fontManager.ttflist)), "DejaVu Sans")
plt.rcParams.update({"font.family": KFONT, "axes.unicode_minus": False, "font.size": 10,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#9aa0a6",
                     "axes.grid": True, "grid.color": "#e8eaed", "grid.linewidth": 0.8})
C1, C2, C3, MUTED = "#2f6fdb", "#e8710a", "#7e57c2", "#5f6368"


def load_csv(code):
    with open(D("data", "history", f"{code}.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["close"] = float(r["close"])
        for k in ("volume", "oi", "foreign", "inst", "indiv"):
            r[k] = int(float(r[k]))
        r["t"] = datetime.strptime(r["date"], "%Y-%m-%d")
    return rows


def png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


int_ = lambda v: f"{v:,}"
sgn = lambda v: ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):,}"
pct = lambda v: ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.2f}%"
arrow = lambda v: "▲" if v > 0 else "▼" if v < 0 else ""
esc = lambda s: html.escape(str(s))


def main():
    rep = json.load(open(D("reports", "latest.json"), encoding="utf-8"))
    day = date.fromisoformat(rep["date"])
    c = contracts.front_and_next(day)
    front_all, nxt_all = load_csv(c["front"]["code"]), load_csv(c["next"]["code"])
    front = [r for r in front_all if r["date"] <= rep["date"]]
    nxt = [r for r in nxt_all if r["date"] <= rep["date"]]
    cyc = [r for r in front if r["date"] > c["prev_expiry"]]
    last, prev = front[-1], front[-2]
    if last["date"] != rep["date"]:
        raise SystemExit(f"history has no row for {rep['date']} (last {last['date']})")

    # ---- investor split: total (Daum) = regular + night (KRX T+1) ----
    tot = {"외국인": last["foreign"], "기관": last["inst"], "개인": last["indiv"]}
    night = None
    snap = D("data", "night", f"{rep['date']}.json")
    if os.path.exists(snap):
        fl = json.load(open(snap, encoding="utf-8")).get("fields", {})
        if "foreignSettlement" in fl:
            night = {"외국인": fl["foreignSettlement"], "기관": fl.get("institutionSettlement", 0), "개인": fl.get("privateSettlement", 0)}
    if night is None and rep.get("night_investors"):
        night = rep["night_investors"]
    flows = [{"inv": k, "night": night[k] if night else None, "regular": (tot[k] - night[k]) if night else None, "total": tot[k]} for k in tot]

    # ---- metrics ----
    an = D("data", "latest.json")
    an = json.load(open(an, encoding="utf-8")) if os.path.exists(an) else {}
    if an.get("date") != rep["date"]:
        an = {}
    noi = {r["date"]: r["oi"] for r in nxt}
    for r in front:
        r["oi_total"] = r["oi"] + noi.get(r["date"], 0)
    cum_series, run = [], 0
    for r in cyc:
        run += r["foreign"]
        cum_series.append(run)
    cum = cum_series[-1]
    tot_chg = last["oi_total"] - prev["oi_total"]
    tot_streak = 0
    for a_, b_ in zip(reversed(front[:-1]), reversed(front[1:])):
        if b_["oi_total"] < a_["oi_total"]:
            tot_streak += 1
        else:
            break
    tot_peak = max(cyc, key=lambda r: r["oi_total"])
    streak = 0
    for a, b in zip(reversed(front[:-1]), reversed(front[1:])):
        if b["oi"] < a["oi"]:
            streak += 1
        else:
            break
    peak = max(cyc, key=lambda r: r["oi"])
    fls = [r["foreign"] for r in front]
    base = np.array(fls[-21:-1])
    z = (fls[-1] - base.mean()) / (base.std(ddof=1) or 1)
    chg = round(last["close"] - prev["close"], 2)
    chg_pct = (last["close"] / prev["close"] - 1) * 100
    spot_k200 = None
    snapc = D("data", "snapshots", f"{rep['date']}_close.json")
    if os.path.exists(snapc):
        spot_k200 = (json.load(open(snapc, encoding="utf-8")).get("kospi200") or {}).get("tradePrice")
    basis = round(last["close"] - spot_k200, 2) if spot_k200 else None
    expiry = date.fromisoformat(c["front"]["expiry"])
    days_left = int(np.busday_count(np.datetime64(day, 'D') + np.timedelta64(1, 'D'), np.datetime64(expiry, 'D') + np.timedelta64(1, 'D')))
    roll_pct = nxt[-1]["oi"] / last["oi"] * 100
    nxt_chg = nxt[-1]["oi"] - nxt[-2]["oi"] if len(nxt) > 1 else 0
    # previous expiry, same point
    prev_exp = c["prev_expiry"]
    prev_side = [r for r in front_all if r["date"] <= prev_exp]
    pe_i = len(prev_side) - 1
    prev_roll = [(pe_i - j, prev_side[j]["oi"]) for j in range(max(0, pe_i - 15), pe_i + 1)]
    cur_roll = [(days_left + (len(nxt) - 1 - j), nxt[j]["oi"]) for j in range(max(0, len(nxt) - 10), len(nxt))]
    prev_same = next((v for d_, v in prev_roll if d_ == days_left), None)
    status = rep.get("status", "")

    # ---------- charts ----------
    charts = {}
    if night:
        fig, ax = plt.subplots(figsize=(7.2, 2.3))
        y = np.arange(3)
        nv = [f["night"] for f in flows]; rv = [f["regular"] for f in flows]
        ax.barh(y - 0.18, nv, 0.34, color=C1, label="밤 (야간)")
        ax.barh(y + 0.18, rv, 0.34, color=C2, label="낮 (정규장)")
        ax.axvline(0, color=MUTED, lw=1)
        ax.set_yticks(y, [f["inv"] for f in flows]); ax.invert_yaxis()
        m = max(abs(v) for v in nv + rv) * 1.3
        ax.set_xlim(-m, m)
        for yy, v, off in [(i - 0.18, nv[i], 0) for i in range(3)] + [(i + 0.18, rv[i], 0) for i in range(3)]:
            ax.text(v + (m * 0.02 if v >= 0 else -m * 0.02), yy, sgn(v), va="center", ha="left" if v >= 0 else "right", fontsize=9)
        ax.set_xlabel("순매수 계약 (+ 산 쪽이 많음 / − 판 쪽이 많음)", color=MUTED)
        ax.legend(loc="lower right", frameon=False, fontsize=9); ax.grid(axis="y", visible=False)
        charts["flow"] = png(fig)

    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    ax.plot([r["t"] for r in cyc], [r["oi_total"] for r in cyc], color=C1, lw=2, label="전체 (최근월+다음 월물)")
    ax.plot([r["t"] for r in cyc], [r["oi"] for r in cyc], color=MUTED, lw=1.2, ls="--", label="최근월물만")
    for r_, lab in [(tot_peak, "최고"), (last, "오늘")]:
        ax.scatter([r_["t"]], [r_["oi_total"]], color=C1, zorder=3)
        ax.annotate(f"{lab} {int_(r_['oi_total'])}", (r_["t"], r_["oi_total"]), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=9, fontweight="bold")
    ax.legend(frameon=False, fontsize=8.5, loc="upper left")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%-m/%-d")); ax.set_ylabel("계약", color=MUTED)
    charts["oi"] = png(fig)

    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    pr = sorted(prev_roll, reverse=True); cr = sorted(cur_roll, reverse=True)
    ax.plot([d_ for d_, _ in pr], [v for _, v in pr], color=MUTED, lw=2, marker="o", ms=3, label=f"지난 만기 ({prev_exp[5:7]}월)")
    ax.plot([d_ for d_, _ in cr], [v for _, v in cr], color=C2, lw=2.4, marker="o", ms=4, label=f"이번 만기 ({c['front']['expiry'][5:7]}월)")
    ax.annotate(f"오늘 {int_(cr[-1][1])}", (cr[-1][0], cr[-1][1]), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=9, fontweight="bold")
    ax.invert_xaxis(); ax.set_xlabel("만기까지 남은 거래일", color=MUTED); ax.set_ylabel("다음 월물 미결제 (계약)", color=MUTED)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.legend(frameon=False, fontsize=9)
    charts["roll"] = png(fig)

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.2, 4.0), sharex=True, gridspec_kw={"height_ratios": [1.4, 1]})
    ts = [r["t"] for r in cyc]
    a1.plot(ts, [r["close"] for r in cyc], color=C1, lw=2)
    a1.set_title("선물 가격 (최근월물)", loc="left", fontsize=10, fontweight="bold")
    a2.bar(ts, cum_series, color=C3, width=0.8)
    a2.axhline(0, color=MUTED, lw=1); a2.set_title("외국인 순매수 누적 (계약, 지난 만기 이후 변화량)", loc="left", fontsize=10, fontweight="bold")
    a2.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+,.0f}"))
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%-m/%-d"))
    charts["cum"] = png(fig)

    # ---------- HTML ----------
    fr = next(f for f in flows if f["inv"] == "외국인")
    sp = rep.get("spot", {})
    tag = f'<span class="tag">{esc(status)}</span>' if status else ""

    def card(label, value, sub, help_):
        return f'<div class="card"><div class="cl">{esc(label)}</div><div class="cv">{esc(value)}</div><div class="cs">{esc(sub)}</div><div class="ch">{esc(help_)}</div></div>'

    cards = "".join([
        card("코스피200 선물 종가 (최근월물)", f"{last['close']:,.2f}", f"전일 대비 {arrow(chg)}{abs(chg):,.2f} ({pct(chg_pct)})", "코스피200 지수의 '미래 가격'에 거는 계약의 오늘 마지막 가격이에요."),
        card("외국인 선물 순매수 (낮)" if night else "외국인 선물 순매수 (합계)", sgn(fr["regular"]) if night else sgn(fr["total"]),
             f"밤 {sgn(fr['night'])} · 합계 {sgn(fr['total'])}" if night else "정규장+직전 야간 합계", "+는 산 계약이 더 많다는 뜻, −는 판 계약이 더 많다는 뜻이에요."),
        card("전체 미결제약정 (최근월+다음 월물)", int_(last["oi_total"]), f"전일 대비 {sgn(tot_chg)}" + (f" · {tot_streak}일 연속 감소" if tot_streak else ""), "아직 정리되지 않은 계약 수예요. 계약마다 사는 쪽과 파는 쪽이 짝이라, 늘면 판이 커진 것이고 줄면 판이 작아진 거예요. 방향은 알려주지 않아요."),
        card(f"외국인 순매수 누적 ({c['prev_expiry'][5:].replace('-', '/')} 이후)", sgn(cum), "그 기간 산 계약 − 판 계약의 합", "외국인이 지금 몇 계약을 들고 있는지(잔고)는 공개되지 않아요. 이 숫자는 그동안의 변화량이에요."),
    ])

    price_rows = [("코스피200 선물 (최근월물)", f"{last['close']:,.2f} pt", f"{arrow(chg)}{abs(chg):,.2f} ({pct(chg_pct)})")]
    if spot_k200:
        price_rows.append(("코스피200 지수 (현물)", f"{spot_k200:,.2f} pt", ""))
        price_rows.append(("베이시스 (선물 − 현물)", f"{basis:+.2f} pt", "선물이 더 비쌈" if basis >= 0 else "선물이 더 쌈"))
    price_rows.append(("거래량", f"{int_(last['volume'])}계약", f"전일 {int_(prev['volume'])}계약"))
    if rep.get("night_close"):
        nc = rep["night_close"]
        price_rows.append(("야간선물 마감 (전날 밤~오늘 06시)", f"{nc['close']:,.2f} pt", f"전날 낮 종가 대비 {pct(nc['pct'])} (출처: {nc.get('source', '')})"))
    price_tbl = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td><td>{esc(cc)}</td></tr>" for a, b, cc in price_rows)

    if night:
        flow_tbl = "".join(f"<tr><td>{f['inv']}</td><td>{sgn(f['night'])}</td><td>{sgn(f['regular'])}</td><td>{sgn(f['total'])}</td></tr>" for f in flows)
        flow_head = "<tr><th>투자자</th><th>밤 (야간)</th><th>낮 (정규장)</th><th>합계</th></tr>"
    else:
        flow_tbl = "".join(f"<tr><td>{f['inv']}</td><td>{sgn(f['total'])}</td></tr>" for f in flows)
        flow_head = "<tr><th>투자자</th><th>합계 (정규장+직전 야간)</th></tr>"

    spot_items = []
    if sp:
        if "kospi" in sp:
            spot_items.append(f"코스피 <b>{sp['kospi']:,.2f}</b> ({pct(sp.get('kospi_pct', 0))}) · 코스닥 <b>{sp.get('kosdaq', 0):,.2f}</b> ({pct(sp.get('kosdaq_pct', 0))})")
        if "foreign_eok" in sp:
            spot_items.append(f"코스피 투자자별 현물 순매수: 외국인 <b>{sgn(sp['foreign_eok'])}억원</b>, 기관 {sgn(sp.get('inst_eok', 0))}억원, 개인 {sgn(sp.get('indiv_eok', 0))}억원")
        if sp.get("note"):
            spot_items.append(esc(sp["note"]))
    spot_items.append(esc(sp.get("program", "프로그램 매매(차익/비차익): 확인된 수치가 없어요.")) if sp.get("program") else "프로그램 매매(차익/비차익): 확인된 수치가 없어요.")

    interp = "".join(f'<div class="ins"><b>{esc(i["title"])}</b>{esc(i["text"])}</div>' if isinstance(i, dict) else f'<div class="ins">{esc(i)}</div>' for i in rep.get("interpretation", []))
    watch = "".join(f'<div class="ins"><b>{esc(i["title"])}</b>{esc(i["text"])}</div>' if isinstance(i, dict) else f'<div class="ins">{esc(i)}</div>' for i in rep.get("watch", []))
    img = lambda k, alt: f'<img src="{charts[k]}" alt="{esc(alt)}">' if k in charts else ""

    # ---- scenarios (written by the Claude task; falls back to analyze.py candidates) ----
    scen = rep.get("scenarios") or [{"title": x["title"], "likelihood": "", "evidence": " · ".join(x["why"]),
                                     "if_right": x["if_right"], "if_wrong": x["if_wrong"]} for x in an.get("scenario_candidates", [])]
    scen_html = "".join(
        f'<div class="ins"><b>{chr(65 + i)}. {esc(x["title"])}{(" <span class=lk>가능성 " + esc(x["likelihood"]) + "</span>") if x.get("likelihood") else ""}</b>'
        f'<div class="ev">근거 · {esc(x.get("evidence", ""))}</div>{("<div>" + esc(x["reason"]) + "</div>") if x.get("reason") else ""}'
        f'<div class="ok">확인 신호 → {esc(x.get("if_right", ""))}</div><div class="ng">아니라면 → {esc(x.get("if_wrong", ""))}</div></div>'
        for i, x in enumerate(scen))
    yc = rep.get("yesterday_check")
    yc_html = f'<div class="box"><b>어제 시나리오 점검</b><br>{esc(yc)}</div>' if yc else ""
    rg = rep.get("regime")
    rg_html = f'<div class="box"><b>오늘의 국면</b><br>{esc(rg)}</div>' if rg else ""
    intraday_html = ""
    it = (an.get("intraday") or {}).get("points") if an else None
    if it:
        rows = "".join(f"<tr><td>{p['time']}</td><td>{p['price'] if p['price'] is not None else '-'}</td>"
                       f"<td>{sgn(p['foreign_regular']) if p['foreign_regular'] is not None else sgn(p['foreign_total']) + ' (합계)'}</td>"
                       f"<td>{sgn(p['oi_change']) if p['oi_change'] is not None else '-'}</td></tr>" for p in it)
        tail = an["intraday"].get("after_last_point") or {}
        tail_txt = (f"<p>마지막 스냅샷({tail['from']}) 이후 장 마감까지 외국인은 <b>{sgn(tail['foreign_change'])}계약</b>"
                    f"{', 미결제약정은 <b>' + sgn(tail['oi_change']) + '계약</b>' if tail.get('oi_change') is not None else ''} 변했어요. 이 구간에 동시호가가 들어 있어요.</p>") if tail.get("foreign_change") is not None else ""
        intraday_html = (f"</div><div class='sec'><h2>⑦ 장중 흐름 — 언제 샀고 언제 팔았나</h2>"
                         f"<p class='what'>오후 세 번 찍어 둔 숫자예요. 오후 2시 45분 전 흐름은 그날 지수에, 마지막 1시간 흐름은 다음 날에 더 영향을 준다고 보는 시각이 있어요. 시각은 실제 수집 시각이에요.</p>"
                         f"<table><tr><th>시각</th><th>선물가</th><th>외국인 누적(낮)</th><th>미결제 변화(전일 대비)</th></tr>{rows}</table>{tail_txt}")

    doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 14mm 14mm 16mm; @bottom-center {{ content: "코스피200 선물 데일리 브리핑 · {rep['date']} · " counter(page) " / " counter(pages); font-size: 8pt; color: #888; }} }}
body {{ font-family: '{KFONT}', sans-serif; color: #202124; font-size: 10pt; line-height: 1.6; }}
h1 {{ font-size: 20pt; margin: 0; }} .date {{ color: #5f6368; font-size: 9pt; margin: 2px 0 10px; }}
.tag {{ display: inline-block; border: 1px solid #e8710a; color: #e8710a; border-radius: 10px; padding: 0 8px; font-size: 8.5pt; margin-left: 6px; }}
.lead {{ font-size: 12pt; background: #f1f3f4; border-radius: 8px; padding: 10px 14px; margin: 0 0 12px; }}
.cards {{ display: flex; flex-wrap: wrap; gap: 8px; }} .card {{ width: calc(50% - 28px); border: 1px solid #dadce0; border-radius: 8px; padding: 10px; }}
.cl {{ font-size: 8.5pt; color: #5f6368; }} .cv {{ font-size: 17pt; font-weight: 700; }} .cs {{ font-size: 8.5pt; color: #5f6368; }}
.ch {{ font-size: 8.5pt; color: #5f6368; border-top: 1px dashed #dadce0; margin-top: 6px; padding-top: 4px; }}
.part {{ margin: 18px 0 4px; color: #5f6368; font-size: 9pt; letter-spacing: .05em; border-top: 2px solid #202124; padding-top: 6px; font-weight: 700; }}
h2 {{ font-size: 12.5pt; margin: 14px 0 2px; }} .what {{ color: #5f6368; margin: 0 0 6px; font-size: 9.5pt; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9.5pt; }} td, th {{ border-bottom: 1px solid #e8eaed; padding: 5px 6px; text-align: right; }}
td:first-child, th:first-child {{ text-align: left; }} th {{ color: #5f6368; font-weight: 600; font-size: 8.5pt; }}
img {{ width: 100%; margin: 4px 0; }} .box {{ background: #f8f9fa; border-left: 3px solid #2f6fdb; padding: 8px 12px; margin: 6px 0; }}
.note {{ font-size: 8.5pt; color: #5f6368; }} .ins {{ border: 1px solid #dadce0; border-radius: 8px; padding: 8px 12px; margin: 6px 0; }} .ins b {{ display: block; }}
ul {{ margin: 0; padding-left: 1.2em; }} .lk {{ font-weight: 400; font-size: 8.5pt; color: #e8710a; margin-left: 6px; }}
.ev {{ color: #5f6368; font-size: 9pt; margin: 2px 0; }} .ok {{ color: #1e8e3e; font-size: 9.5pt; }} .ng {{ color: #d93025; font-size: 9.5pt; }} dt {{ font-weight: 700; margin-top: 6px; }} dd {{ margin: 0 0 0 0; color: #5f6368; }}
.sec {{ break-inside: avoid; }} .part {{ break-after: avoid; }} img {{ max-height: 70mm; object-fit: contain; }}
</style></head><body>
<h1>코스피200 선물 데일리 브리핑{tag}</h1>
<div class="date">{rep['date']} 장 마감 기준 · 1부는 확인된 숫자, 2부는 그 숫자로 세운 시나리오예요.</div>
<div class="lead">{esc(rep.get('headline', ''))}</div>
<div class="cards">{cards}</div>

<div></div><div class="part">1부 · 오늘의 숫자 (확인된 사실)</div>
</div><div class="sec"><h2>① 가격 — 선물과 지수는 어떻게 끝났나</h2>
<p class="what">선물은 지수의 미래 가격에 거는 계약이라 보통 지수와 거의 같이 움직여요. 둘의 차이를 베이시스라고 불러요.</p>
<table><tr><th>항목</th><th>값</th><th>비교</th></tr>{price_tbl}</table>

</div><div class="sec"><h2>② 누가 선물을 샀고 팔았나</h2>
<p class="what">막대가 오른쪽(+)이면 산 계약이 더 많았고, 왼쪽(−)이면 판 계약이 더 많았다는 뜻이에요. 밤(야간)과 낮(정규장)을 나눠서 봐요.</p>
{img('flow', '투자자별 야간·정규장 순매수')}
<table>{flow_head}{flow_tbl}</table>
<p class="note">단위: 계약. 출처: 다음 금융(합계, KRX와 일치 확인){', 야간분은 장 시작 전 스냅샷 또는 KRX' if night else ''}. 선물 1계약 = 지수 × 25만원 (오늘 기준 약 {last['close'] * 250000 / 1e8:.1f}억원).</p>

</div><div class="sec"><h2>③ 미결제약정 — 판이 커졌나, 작아졌나</h2>
<p class="what">미결제약정은 아직 끝나지 않은 계약 수예요. 계약 하나에는 사는 쪽과 파는 쪽이 늘 한 명씩 있어요. 그래서 이 숫자는 '판이 커졌나, 작아졌나'만 알려주고, 누가 어느 쪽에 섰는지는 알려주지 않아요.</p>
{img('oi', '미결제약정 추이')}
<div class="box">전체 미결제약정(최근월+다음 월물)은 <b>{int_(last['oi_total'])}계약</b>으로 전일보다 <b>{sgn(tot_chg)}</b>계약 변했어요{f', <b>{tot_streak}일 연속 감소</b>예요' if tot_streak > 1 else ''}. 최근월물만 보면 {int_(last['oi'])}계약({sgn(last['oi'] - prev['oi'])}), 다음 월물은 {int_(last['oi_total'] - last['oi'])}계약이에요. 이번 사이클 최고치는 {tot_peak['date'][5:].replace('-', '/')}의 {int_(tot_peak['oi_total'])}계약이고, 오늘은 그보다 <b>{int_(abs(last['oi_total'] - tot_peak['oi_total']))}계약</b> {'적어요' if last['oi_total'] <= tot_peak['oi_total'] else '많아요'}.</div>
<p class="note">②의 투자자별 순매수가 모든 월물 합계라서, 미결제약정도 두 월물을 합쳐서 봐요.</p>

</div><div class="sec"><h2>④ 현물 시장 — 주식시장 자체는 어땠나</h2>
<p class="what">선물이 아닌 실제 주식(현물) 시장의 결과예요. 기사 기준 잠정치라 최종치와 조금 다를 수 있어요.</p>
<ul>{''.join(f'<li>{s}</li>' for s in spot_items)}</ul>

</div><div class="sec"><h2>⑤ 만기와 다음 월물 — 포지션을 옮기고 있나</h2>
<p class="what">선물 계약은 만기일에 끝나요. 계속 들고 가려는 사람은 다음 월물로 옮기는데, 이걸 '롤오버'라고 해요. 지난 만기 때와 같은 시점끼리 비교해요.</p>
{img('roll', '롤오버 비교')}
<div class="box">최근월물({c['front']['label']}) 만기는 <b>{c['front']['expiry']}</b>이고 오늘 이후 <b>{days_left}거래일</b> 남았어요. 다음 월물({c['next']['label']}) 미결제약정은 <b>{int_(nxt[-1]['oi'])}계약</b> (전일 대비 {sgn(nxt_chg)})으로 최근월물의 <b>{roll_pct:.2f}%</b> 수준이에요.{f' 지난 만기 같은 시점에는 {int_(prev_same)}계약이었어요.' if prev_same else ''}</div>

</div><div class="sec"><h2>⑥ 이번 사이클 외국인 순매수 흐름</h2>
<p class="what">위는 선물 가격, 아래는 지난 만기 다음 날부터 외국인 순매수를 날마다 더한 값이에요. 언제부터 산 계약이 더 많았고 어디서 꺾였는지 흐름을 보는 용도예요.</p>
{img('cum', '선물 가격과 외국인 순매수 누적')}
<div class="box">지난 만기 이후 외국인 순매수 합은 <b>{sgn(cum)}계약</b>이에요. 최근 5일 합은 <b>{sgn(sum(fls[-5:]))}</b>계약, 20일 합은 <b>{sgn(sum(fls[-20:]))}</b>계약이에요. 오늘 외국인 거래 규모는 평소 대비 {z:+.2f}로 {'평소보다 뚜렷이 컸어요(±1.5 이상)' if abs(z) >= 1.5 else '평소 범위 안이에요(±1.5 미만)'}.</div>
<p class="note">순매수 누적은 그 기간 외국인의 '산 계약 − 판 계약' 변화량이에요. 거래소가 투자자별 보유 계약을 공개하지 않아서, 외국인이 지금 어느 쪽에 몇 계약을 들고 있는지는 알 수 없어요.</p>

</div><div class="part">2부 · 해석 (숫자로 세운 시나리오)</div>
</div><div class="sec"><h2>⑧ 오늘의 시나리오</h2>
<p class="what">미결제약정의 양과 증감을 중심으로, 오늘 숫자로 설명할 수 있는 갈래를 2~3개 세웠어요. 하나로 확정하지 않고, 내일 어떤 숫자가 나오면 어느 쪽이 맞는지 같이 적었어요.</p>
{yc_html}
{rg_html}
{scen_html}
</div><div class="sec"><h2>⑨ 시장 맥락</h2>
<p class="what">선물 숫자 밖에서 오늘 함께 볼 만한 사실이에요.</p>
{interp}
</div><div class="sec"><h2>⑩ 내일 확인할 숫자</h2>
<p class="what">매수·매도 추천이 아니라, 내일 어떤 숫자가 나오면 어느 시나리오에 가까운지 정리했어요.</p>
{watch}

</div><div class="part">3부 · 용어 풀이</div>
<dl>
<dt>선물</dt><dd>미래의 정해진 날에 지금 정한 가격으로 사고팔기로 약속하는 계약이에요. 코스피200 선물은 코스피200 지수에 거는 계약이에요.</dd>
<dt>계약</dt><dd>선물 거래 단위예요. 1계약 = 지수 × 25만원이에요.</dd>
<dt>순매수 / 순매도</dt><dd>산 계약 수에서 판 계약 수를 뺀 값이에요. +면 순매수, −면 순매도예요.</dd>
<dt>미결제약정</dt><dd>아직 정리되지 않고 남아 있는 계약 수예요. 계약마다 사는 쪽과 파는 쪽이 짝이라, 늘면 판이 커진 것이고 줄면 판이 작아진 거예요. 방향은 알려주지 않아요.</dd>
<dt>야간선물(야선) / 정규장(주선)</dt><dd>밤 18:00~다음 날 06:00 거래 / 낮 08:45~15:45 거래예요. 거래소는 야간 거래를 끝나는 날 날짜로 집계해요.</dd>
<dt>베이시스</dt><dd>선물 가격 − 지수(현물). 플러스면 선물이 비싸고, 마이너스면 선물이 싸요.</dd>
<dt>차익거래</dt><dd>선물과 현물 가격 차이를 이용해 한쪽을 사고 다른 쪽을 동시에 파는 거래예요. 방향이 아니라 차이를 노려요.</dd>
<dt>만기 / 롤오버</dt><dd>만기는 계약이 끝나는 날(3·6·9·12월 둘째 목요일)이에요. 롤오버는 끝나는 계약을 정리하고 다음 월물로 옮기는 거예요.</dd>
<dt>시나리오</dt><dd>오늘 숫자로 설명할 수 있는 여러 갈래예요. 다음 날 숫자로 어느 쪽에 가까웠는지 확인해요.</dd>
<dt>사이클</dt><dd>지난 분기 만기 다음 날부터 이번 만기까지의 기간이에요.</dd>
</dl>
<p class="note" style="margin-top:14px">출처: 다음 금융 공개 API(선물 시세·투자자별·미결제), 한국거래소 집계 기준. 현물 수치는 마감 시황 기사 잠정치. 해석은 Claude가 쓴 추정이며 투자 조언이 아니에요.</p>
</div></body></html>"""
    from weasyprint import HTML
    os.makedirs(D("reports"), exist_ok=True)
    out = D("reports", f"briefing-{rep['date']}.pdf")
    HTML(string=doc).write_pdf(out)
    print(out)


if __name__ == "__main__":
    main()
