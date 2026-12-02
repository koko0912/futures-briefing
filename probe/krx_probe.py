"""One-off probe: can GitHub runners read KRX investor stats without logging in?"""
import http.cookiejar
import json
import os
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
REF = "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201"
cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def req(url, data=None):
    r = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Referer": REF, "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
    try:
        with op.open(r, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return None, repr(e)


out = {}
st, _ = req(REF)
out["landing_status"] = st
out["cookies"] = [c.name for c in cj]
for isu in ("KR___FUK2I", "KR___FUKQI"):
    for agg, name in (("0", "regular"), ("2", "night"), ("", "all")):
        body = urllib.parse.urlencode({
            "bld": "dbms/MDC/STAT/standard/MDCSTAT13102", "locale": "ko_KR", "prodId": "",
            "strtDd": "20261125", "endDd": "20261202", "inqTpCd": "2", "prtType": "QTY",
            "prtCheck": "SUN", "isuCd": isu, "aggBasTpCd": agg, "share": "1", "csvxls_isNo": "false"}).encode()
        s, txt = req("https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", body)
        out[f"{isu}_{name}"] = {"status": s, "body": txt[:700]}
os.makedirs("probe", exist_ok=True)
json.dump(out, open("probe/result.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1))
