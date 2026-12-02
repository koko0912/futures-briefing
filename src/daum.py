"""Minimal client for the public JSON API behind m.finance.daum.net (no login, no cookies)."""
import json
import time
import urllib.parse
import urllib.request

BASE = "https://m.finance.daum.net"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
    "Referer": "https://m.finance.daum.net/domestic/futures",
    "Accept": "application/json",
}


def _get(path: str, retries: int = 3):
    url = f"{BASE}/api/home/sec?path={urllib.parse.quote(path, safe='')}"
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network / JSON errors
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"Daum API failed for {path}: {last}")


def days(code: str, max_pages: int = 5, per_page: int = 100):
    """Daily rows, newest first. Investor fields are KOSPI200-futures totals of
    regular session + the night session that ENDED that morning (KRX T+1 rule)."""
    rows = []
    for page in range(1, max_pages + 1):
        j = _get(f"/api/future/{code}/days?pagination=true&page={page}&perPage={per_page}")
        data = j.get("data") or []
        rows += data
        if page >= j.get("totalPages", 1) or not data:
            break
    return rows


def snapshot(code: str):
    """Current quote object for one contract (raw)."""
    return _get(f"/api/futures/{code}")
