"""Build the daily briefing PDF from data/latest.json (analyze.py) and reports/latest.json (Claude task).

Layout (knowledge/08 v2):
  page 1  headline, key insight + key question, 4 cards
  part 1  facts: time-matched spot vs futures table, open interest, rollover ratio vs past expiries,
          foreign net-buying flow vs price
  part 2  yesterday's check, today's regime, axis-1 and axis-2 scenarios, numbers to watch, context
  notes   compact glossary and data notes
Output: reports/briefing-YYYY-MM-DD.pdf
"""
import base64
import csv
import html
import io
import json
import os
import sys
from datetime import date, datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import FuncFormatter, FixedLocator

sys.path.insert(0, os.path.dirname(__file__))
import contracts  # noqa: E402
import stats  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
D = lambda *p: os.path.join(ROOT, *p)

for f in font_manager.findSystemFonts():
    if "NotoSansCJK" in f or "NotoSansKR" in f:
        font_manager.fontManager.addfont(f)
KFONT = next((n for n in ("Noto Sans CJK KR", "Noto Sans KR") if any(n == x.name for x in font_manager.fontManager.ttflist)), "DejaVu Sans")
plt.rcParams.update({"font.family": KFONT, "axes.unicode_minus": False, "font.size": 9.5,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#9aa0a6",
                     "axes.grid": True, "grid.color": "#e8eaed", "grid.linewidth": 0.8})
C1, C2, C3, MUTED = "#2f6fdb", "#e8710a", "#7e57c2", "#5f6368"

int_ = lambda v: f"{v:,}" if v is not None else "확인 불가"
sgn = lambda v: (("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):,}") if v is not None else "확인 불가"
pct = lambda v: (("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):.2f}%") if v is not None else "-"
esc = lambda s: html.escape(str(s)) if s is not None else ""


def png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def J(*p):
    path = D(*p)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def main():
    rep = J("reports", "latest.json")
    an = J("data", "latest.json") or {}
    if an.get("date") != rep["date"]:
        raise SystemExit(f"data/latest.json is for {an.get('date')}, report is for {rep['date']}")
    day = rep["date"]
    series = [r for r in stats.build_series() if r["date"] <= day]
    last, prev = series[-1], series[-2]
    cyc = [r for r in series if r["front_expiry"] == last["front_expiry"]]
    c = an["contracts"]
    FL = f"{int(c['front']['label'][5:7])}월물"
    NL = f"{int(c['next']['label'][5:7])}월물"
    inv = an["investors"]
    st_ = an["stats"]
    ec = an["expiry_compare"]
    oi = an["oi_total"]
    notional = last["close"] * 250000 / 1e8  # 억원 per contract

    # ---- investors: time-matched (night from data, else from report) ----
    night = inv.get("night") or ({"foreign": rep["night_investors"].get("외국인"), "inst": rep["night_investors"].get("기관"),
                                  "indiv": rep["night_investors"].get("개인")} if rep.get("night_investors") else None)
    regular = inv.get("regular")
    total = inv.get("total")
    if regular is None and total and night and night.get("foreign") is not None:
        regular = {k: (total[k] - night[k]) if night.get(k) is not None else None for k in total}
    if total is None and regular and night and night.get("foreign") is not None:
        total = {k: (regular[k] + night[k]) if night.get(k) is not None else None for k in regular}
    if regular is None and rep.get("regular_provisional"):
        rp = rep["regular_provisional"]
        regular = {"foreign": rp.get("외국인"), "inst": rp.get("기관"), "indiv": rp.get("개인")}
        inv = {**inv, "status": "provisional", "timing": "정규장은 15:50 수집 당시 잠정치, 합계는 저녁 확정치(정규장 확정 + 야간)"}
    reg_label = "정규장 (15:50 잠정)" if inv["status"] == "provisional" else ("정규장 (확정, 합계−야간 계산)" if inv.get("regular") is None and regular else "정규장 (확정)")
    sp = rep.get("spot", {})

    # ---------- charts ----------
    charts = {}
    fig, ax = plt.subplots(figsize=(7.2, 2.2))
    ts = [datetime.strptime(r["date"], "%Y-%m-%d") for r in cyc]
    ax.plot(ts, [r["oi_total"] for r in cyc], color=C1, lw=2, label="전체 (최근월+다음 월물)")
    ax.plot(ts, [r["oi_front"] for r in cyc], color=MUTED, lw=1.1, ls="--", label="최근월물만")
    pk = max(cyc, key=lambda r: r["oi_total"])
    for r_, lab in [(pk, "최고"), (last, "오늘")]:
        t_ = datetime.strptime(r_["date"], "%Y-%m-%d")
        ax.scatter([t_], [r_["oi_total"]], color=C1, zorder=3)
        ax.annotate(f"{lab} {int_(r_['oi_total'])}", (t_, r_["oi_total"]), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8.5, fontweight="bold")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:,.0f}천"))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%-m/%-d"))
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    charts["oi"] = png(fig)

    # rollover: next/front ratio by days left, past expiries vs now (log scale)
    pats = [e for e in stats.expiry_patterns(series) if len(e["path"]) > 1]
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    full = stats.build_series()
    for e, col in zip(pats, ["#9aa0a6", "#c4c7c5", "#bdc1c6"]):
        rows = [r for r in full if r["front_expiry"] == e["expiry"] and 1 <= r["days_left"] <= 15 and r["oi_front"]]
        ax.plot([r["days_left"] for r in rows], [r["oi_next"] / r["oi_front"] * 100 for r in rows], color=col, lw=1.6, marker="o", ms=2.5,
                label=f"지난 만기 {e['expiry'][5:7]}월물")
    cur = [r for r in cyc if r["days_left"] <= 15 and r["oi_front"]]
    ax.plot([r["days_left"] for r in cur], [r["oi_next"] / r["oi_front"] * 100 for r in cur], color=C2, lw=2.4, marker="o", ms=4,
            label=f"이번 만기 {c['front']['expiry'][5:7]}월물")
    if cur:
        ax.annotate(f"오늘 {cur[-1]['oi_next'] / cur[-1]['oi_front'] * 100:.1f}%", (cur[-1]["days_left"], cur[-1]["oi_next"] / cur[-1]["oi_front"] * 100),
                    textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8.5, fontweight="bold", color=C2)
    ax.set_yscale("log")
    ax.yaxis.set_major_locator(FixedLocator([2, 5, 10, 25, 50, 100, 200]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}%"))
    ax.invert_xaxis()
    ax.set_xlabel("만기까지 남은 거래일", color=MUTED)
    ax.set_ylabel("다음 월물 ÷ 최근월물", color=MUTED)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    charts["roll"] = png(fig)

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.2, 3.3), sharex=True, gridspec_kw={"height_ratios": [1.2, 1]})
    cum, run = [], 0
    for r in cyc:
        run += r["foreign"]
        cum.append(run)
    a1.plot(ts, [r["close"] for r in cyc], color=C1, lw=2)
    a1.set_title("선물 가격 (최근월물)", loc="left", fontsize=9.5, fontweight="bold")
    a2.bar(ts, cum, color=C3, width=0.8)
    a2.axhline(0, color=MUTED, lw=1)
    a2.set_title("외국인 순매수 누적 (계약, 지난 만기 다음 날부터의 변화량)", loc="left", fontsize=9.5, fontweight="bold")
    a2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+,.0f}"))
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%-m/%-d"))
    charts["cum"] = png(fig)
    img = lambda k, alt: f'<img src="{charts[k]}" alt="{esc(alt)}">' if k in charts else ""

    # ---------- page 1 ----------
    chg = an["front"]["change"]
    same = ec.get("same_point_past", [])
    ratio = ec["today"]["next_ratio_pct"]

    def card(label, value, sub, help_):
        return f'<div class="card"><div class="cl">{esc(label)}</div><div class="cv">{esc(value)}</div><div class="cs">{sub}</div><div class="ch">{esc(help_)}</div></div>'

    f_reg = regular["foreign"] if regular else None
    f_night = night["foreign"] if night else None
    f_tot = total["foreign"] if total else None
    cards = "".join([
        card("코스피200 선물 (최근월물)", f"{last['close']:,.2f}", f"전일 대비 {'▲' if chg > 0 else '▼' if chg < 0 else ''}{abs(chg):,.2f} ({pct(an['front']['change_pct'])})",
             f"1계약 명목금액 ≈ {notional:.1f}억원(지수 × 25만원). 실제 필요한 돈(증거금)은 이보다 훨씬 적어요."),
        card("외국인 선물 순매수", sgn(f_tot) if f_tot is not None else sgn(f_reg),
             f"야간 {sgn(f_night)} · {esc(reg_label)} {sgn(f_reg)}" + (" · 하루 합계" if f_tot is not None else ""),
             f"산 계약 − 판 계약. 크기: {st_['foreign']['size']} (z {st_['foreign']['z']}, {st_['foreign']['n']}일 기준)"),
        card("전체 미결제약정", int_(oi["oi"]), f"전일 대비 {sgn(oi['change'])} · {FL} {sgn(oi['front_change'])} / {NL} {sgn(oi['next_change'])}",
             f"정리되지 않은 계약 수. 계약마다 사는 쪽·파는 쪽이 짝이라 방향은 알려주지 않아요. 변화 크기: {st_['oi_total_chg']['size']} (z {st_['oi_total_chg']['z']})"),
        card(f"다음 월물 비율 (만기 {ec['today']['d']}거래일 전)", f"{ratio}%",
             "지난 만기 같은 시점 " + (", ".join(f"{p['expiry'][5:7]}월물 {p['next_ratio_pct']}%" for p in same) if same else "비교 없음"),
             "다음 월물 미결제 ÷ 최근월물 미결제. 만기 전에 계약을 옮기는 속도예요."),
    ])
    insight = rep.get("insight", "")
    question = rep.get("key_question", "")

    # ---------- part 1 tables ----------
    rows = []
    rows.append(("전날 밤 야간 (18:00~06:00)", "장 없음", sgn(f_night), sgn(night["inst"]) if night and night.get("inst") is not None else "확인 불가",
                 sgn(night["indiv"]) if night and night.get("indiv") is not None else "확인 불가"))
    rows.append((f"당일 {reg_label}", f"{sgn(sp.get('foreign_eok'))}억원" if sp.get("foreign_eok") is not None else "확인 불가", sgn(f_reg),
                 sgn(regular["inst"]) if regular and regular.get("inst") is not None else "확인 불가",
                 sgn(regular["indiv"]) if regular and regular.get("indiv") is not None else "확인 불가"))
    if total:
        rows.append(("선물 하루 합계 (야간+정규장)", "-", sgn(total["foreign"]), sgn(total.get("inst")), sgn(total.get("indiv"))))
    flow_tbl = "".join(f"<tr>{''.join(f'<td>{esc(x)}</td>' for x in r)}</tr>" for r in rows)
    night_src = (inv["night"] or {}).get("source") if inv.get("night") else (rep.get("night_source") or ("보고서 작성 시 확인값" if rep.get("night_investors") else "확인 불가"))

    spot_line = ""
    if sp:
        spot_line = (f"코스피 {sp.get('kospi', 0):,.2f} ({pct(sp.get('kospi_pct'))}) · 코스닥 {sp.get('kosdaq', 0):,.2f} ({pct(sp.get('kosdaq_pct'))}) · "
                     f"현물 기관 {sgn(sp.get('inst_eok'))}억 · 개인 {sgn(sp.get('indiv_eok'))}억원. {esc(sp.get('note', ''))} {esc(sp.get('program', ''))}")

    basis = None
    snapc = J("data", "snapshots", f"{day}_close.json")
    if snapc and (snapc.get("kospi200") or {}).get("tradePrice"):
        basis = round(last["close"] - snapc["kospi200"]["tradePrice"], 2)

    # ---------- part 2 ----------
    def scen_block(items, labels):
        out = []
        for i, x in enumerate(items):
            lab = labels[i] if i < len(labels) else str(i + 1)
            if "support" in x or "confirm" in x:  # v2 format
                out.append(
                    f'<div class="ins"><b>{lab}. {esc(x.get("title"))} <span class="lk">{esc(x.get("judgement", ""))}</span></b>'
                    f'<div class="ev">지지 · {esc(x.get("support", ""))}</div><div class="ev">반대 · {esc(x.get("against", ""))}</div>'
                    f'<div class="ev">데이터 신뢰도 · {esc(x.get("reliability", ""))} · 과거 기록 · {esc(x.get("history", ""))}</div>'
                    + (f'<div>{esc(x["premise"])}</div>' if x.get("premise") else "")
                    + f'<div class="ok">확인 신호 → {esc(x.get("confirm", ""))}</div><div class="ng">무효화 → {esc(x.get("invalidate", ""))}</div></div>')
            else:  # v1 format
                out.append(
                    f'<div class="ins"><b>{lab}. {esc(x.get("title"))} <span class="lk">{esc(x.get("likelihood", ""))}</span></b>'
                    f'<div class="ev">근거 · {esc(x.get("evidence", ""))}</div>' + (f'<div>{esc(x["reason"])}</div>' if x.get("reason") else "")
                    + f'<div class="ok">확인 신호 → {esc(x.get("if_right", ""))}</div><div class="ng">무효화 → {esc(x.get("if_wrong", ""))}</div></div>')
        return "".join(out)

    axis1 = rep.get("axis1") or rep.get("scenarios") or []
    axis2 = rep.get("axis2") or []
    items = lambda key: "".join(f'<div class="ins"><b>{esc(i["title"])}</b>{esc(i["text"])}</div>' for i in rep.get(key, []))
    unknowns = rep.get("unknowns") or an.get("unknowns", [])

    doc = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 13mm 13mm 15mm; @bottom-center {{ content: "코스피200 선물 데일리 브리핑 · {day} · " counter(page) " / " counter(pages); font-size: 8pt; color: #888; }} }}
body {{ font-family: '{KFONT}', sans-serif; color: #202124; font-size: 9.6pt; line-height: 1.55; }}
h1 {{ font-size: 18pt; margin: 0; }} .date {{ color: #5f6368; font-size: 8.8pt; margin: 2px 0 8px; }}
.tag {{ display: inline-block; border: 1px solid #e8710a; color: #e8710a; border-radius: 10px; padding: 0 8px; font-size: 8.3pt; margin-left: 6px; vertical-align: middle; }}
.lead {{ font-size: 11pt; margin: 0 0 6px; }}
.insight {{ background: #f1f3f4; border-radius: 8px; padding: 9px 13px; margin: 0 0 9px; }} .insight .q {{ margin-top: 5px; font-weight: 700; color: #2f6fdb; }}
.cards {{ display: flex; flex-wrap: wrap; gap: 7px; }} .card {{ width: calc(50% - 26px); border: 1px solid #dadce0; border-radius: 8px; padding: 8px 9px; }}
.cl {{ font-size: 8.2pt; color: #5f6368; }} .cv {{ font-size: 15.5pt; font-weight: 700; }} .cs {{ font-size: 8.2pt; color: #5f6368; }}
.ch {{ font-size: 8pt; color: #5f6368; border-top: 1px dashed #dadce0; margin-top: 5px; padding-top: 3px; }}
.part {{ margin: 14px 0 2px; color: #5f6368; font-size: 8.8pt; letter-spacing: .05em; border-top: 2px solid #202124; padding-top: 5px; font-weight: 700; }}
h2 {{ font-size: 11.8pt; margin: 11px 0 2px; }} .what {{ color: #5f6368; margin: 0 0 5px; font-size: 9pt; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9pt; }} td, th {{ border-bottom: 1px solid #e8eaed; padding: 4px 5px; text-align: right; }}
td:first-child, th:first-child {{ text-align: left; }} th {{ color: #5f6368; font-weight: 600; font-size: 8.3pt; }}
img {{ width: 100%; margin: 3px 0; max-height: 62mm; object-fit: contain; }} .box {{ background: #f8f9fa; border-left: 3px solid #2f6fdb; padding: 7px 11px; margin: 5px 0; }}
.note {{ font-size: 8.2pt; color: #5f6368; }} .ins {{ border: 1px solid #dadce0; border-radius: 8px; padding: 7px 11px; margin: 5px 0; }} .ins b {{ display: block; }}
.lk {{ font-weight: 400; font-size: 8.3pt; color: #e8710a; margin-left: 4px; }} .ev {{ color: #5f6368; font-size: 8.8pt; margin: 1px 0; }}
.ok {{ color: #1e8e3e; font-size: 9pt; }} .ng {{ color: #d93025; font-size: 9pt; }}
.sec {{ break-inside: avoid; }} .part {{ break-after: avoid; }} h3 {{ font-size: 10.3pt; margin: 8px 0 2px; }}
.gl {{ columns: 2; column-gap: 16px; font-size: 8pt; color: #5f6368; }} .gl p {{ margin: 0 0 3px; break-inside: avoid; }}
</style></head><body>
<h1>코스피200 선물 데일리 브리핑<span class="tag">{esc(rep.get('status', ''))}</span></h1>
<div class="date">{day} 장 마감 기준 · 1부 확인된 숫자 · 2부 숫자로 세운 시나리오</div>
<div class="lead">{esc(rep.get('headline', ''))}</div>
<div class="insight"><b>오늘의 핵심</b><br>{esc(insight)}{f'<div class="q">핵심 질문 · {esc(question)}</div>' if question else ''}</div>
<div class="cards">{cards}</div>

<div class="part">1부 · 확인된 숫자</div>
<div class="sec"><h2>① 시간대별로 본 수급 — 현물과 선물을 같은 시간대끼리</h2>
<p class="what">현물은 낮에만 열려요. 그래서 현물과 비교하는 선물 숫자는 정규장 숫자예요. 야간 선물은 따로 봐요.</p>
<table><tr><th>시간대</th><th>현물 외국인</th><th>선물 외국인</th><th>선물 기관</th><th>선물 개인</th></tr>{flow_tbl}</table>
<p class="note">선물 단위: 계약. 야간 출처: {esc(night_src)}. 정규장 선물: {esc(inv['timing'])}. 외국인·기관·개인 합이 0이 아닌 건 기타법인 등 빠진 주체 몫이에요.
선물 {last['close']:,.2f} · 현물(코스피200) {snapc['kospi200']['tradePrice'] if basis is not None else '-'} · 베이시스(선물 − 현물) {f'{basis:+.2f}pt' if basis is not None else '확인 불가'} · 거래량 {int_(last['volume'])}계약(전일 {int_(prev['volume']) if prev.get('front_expiry') == last.get('front_expiry') else '만기 전 다른 월물이라 비교 생략'}).</p>
<p class="note">{spot_line}</p>
</div>
<div class="sec"><h2>② 미결제약정 — 판이 커졌나, 작아졌나</h2>
{img('oi', '미결제약정 추이')}
<div class="box">전체 {int_(oi['oi'])}계약({sgn(oi['change'])}) = {FL} {int_(last['oi_front'])}({sgn(oi['front_change'])}) + {NL} {int_(last['oi_next'])}({sgn(oi['next_change'])}).
{f"{oi['down_streak']}일 연속 감소 중. " if oi['down_streak'] > 1 else ""}사이클 최고치 {oi['cycle_peak_date'][5:].replace('-', '/')} {int_(oi['cycle_peak'])}계약 대비 {sgn(oi['from_cycle_peak'])}.
{f"최근 급증 구간 {oi['recent_run_up']['from'][5:].replace('-', '/')}~{oi['recent_run_up']['to'][5:].replace('-', '/')} {sgn(oi['recent_run_up']['size'])} 중 고점 대비 {sgn(oi['from_recent_peak'])}." if oi.get('recent_run_up') else ""}</div>
<p class="note">세로축은 0에서 시작하지 않아요(변화를 잘 보이게 하려고). {esc(st_['method'])}</p>
</div>
<div class="sec"><h2>③ 이월 속도 — 지난 만기와 같은 시점끼리</h2>
{img('roll', '다음 월물 비율 비교')}
<div class="box">만기 {c['front']['expiry']}까지 {ec['today']['d']}거래일. 다음 월물 비율 {ratio}% ({', '.join(f"{p['expiry'][5:7]}월물 같은 시점 {p['next_ratio_pct']}%, 그날 최근월 {sgn(p['oi_front_chg'])}" for p in same) or '비교 없음'}).
오늘 최근월 {sgn(oi['front_change'])}, 다음 월물 {sgn(oi['next_change'])}.</div>
<p class="note">세로축은 로그 눈금이에요. {esc(ec['note'])}. 다음 월물이 늘어난 게 기존 계약을 옮긴 건지, 새로 들어온 건지는 월물별 투자자 자료가 없어 구분할 수 없어요.</p>
</div>
<div class="sec"><h2>④ 이번 사이클 외국인 순매수 흐름</h2>
{img('cum', '가격과 외국인 순매수 누적')}
<div class="box">지난 만기 다음 날부터 외국인 순매수 합 {sgn(an['cycle']['foreign_net_cum'])}계약 · 최근 5일 {sgn(an['flow']['foreign_5d'])} · 20일 {sgn(an['flow']['foreign_20d'])}.</div>
<p class="note">누적은 그 기간 '산 계약 − 판 계약'의 변화량이에요. 투자자별 보유 계약은 공개되지 않아서, 외국인이 지금 어느 쪽에 몇 계약을 갖고 있는지는 알 수 없어요.</p>
</div>

<div class="part">2부 · 숫자로 세운 시나리오</div>
{f'<div class="box"><b>어제 시나리오 점검</b> (보낸 원본 기준)<br>{esc(rep["yesterday_check"])}</div>' if rep.get('yesterday_check') else ''}
{f'<div class="box"><b>오늘의 국면</b><br>{esc(rep["regime"])}</div>' if rep.get('regime') else ''}
<div class="sec"><h3>축 1 · 계약은 어디로 가나 (서로 배타적인 길)</h3>{scen_block(axis1, 'ABCDE')}</div>
{f'<div class="sec"><h3>축 2 · 오늘 거래의 성격 (축 1과 동시에 일어날 수 있음)</h3>{scen_block(axis2, '가나다라')}</div>' if axis2 else ''}
<div class="sec"><h3>내일 확인할 숫자</h3>{items('watch')}</div>
<div class="sec"><h3>시장 맥락</h3>{items('interpretation')}</div>
<div class="sec"><h3>이 보고서로 알 수 없는 것</h3><ul class="note">{''.join(f'<li>{esc(u)}</li>' for u in unknowns)}</ul></div>

<div class="part">용어와 기준</div>
<div class="gl">
<p><b>미결제약정</b> 정리되지 않은 계약 수. 계약마다 사는 쪽·파는 쪽이 짝이라 늘면 판이 커지고 줄면 작아져요. 방향은 알려주지 않아요.</p>
<p><b>순매수</b> 산 계약 − 판 계약. 새로 산 것과 이전에 판 것을 되산 것이 섞여 있어요.</p>
<p><b>야간 / 정규장</b> 18:00~다음 날 06:00 / 08:45~15:45. 거래소는 야간을 끝나는 날 날짜로 집계해요.</p>
<p><b>이월(롤오버)</b> 만기가 가까운 계약을 정리하고 다음 월물로 옮기는 것. 만기는 3·6·9·12월 둘째 목요일.</p>
<p><b>베이시스</b> 선물 − 현물. <b>차익거래</b> 둘의 가격 차이를 노려 한쪽을 사고 다른 쪽을 파는 거래.</p>
<p><b>z</b> 오늘 값이 과거 평균에서 표준편차 몇 배 떨어졌는지. |z|&lt;0.5 평소, 1.5 이상 이례적.</p>
<p><b>명목금액</b> 계약 × 지수 × 25만원. 실제 필요한 돈(증거금)과 달라요.</p>
<p><b>출처</b> 다음 금융 공개 API(KRX 집계), 마감 시황 기사. 해석은 Claude의 추정이며 투자 조언이 아니에요.</p>
</div>
</body></html>"""
    from weasyprint import HTML
    os.makedirs(D("reports"), exist_ok=True)
    out = D("reports", f"briefing-{day}.pdf")
    HTML(string=doc).write_pdf(out)
    print(out)


if __name__ == "__main__":
    main()
