"""The extraction ladder as code. Each rung fetches one URL its own way and returns a Page.

Rungs, cheapest first:
  plain    python-requests with its default identity (what most first scripts send)
  headers  the same client with the headers a real Chrome sends
  tls      curl_cffi impersonating a real browser TLS and HTTP/2 fingerprint
  browser  a real Chrome driven by patchright (or Playwright), headless
  headed   the same browser with a visible window, for sites that score headless tells
Any rung can go out through a proxy when $PROXY_URI is set and the caller asks for it.
"""
import json
import os
import pathlib
import random
import time

from . import detect

RUNGS = ["plain", "headers", "tls", "browser", "headed"]

CHROME_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/142.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

DEFAULT_PROFILE = pathlib.Path(os.environ.get("WEBSCRAPE_HOME", pathlib.Path.home() / ".webscrape")) / "browser-profile"


class Page:
    """What a rung got back. `json` holds JSON responses the browser saw (XHR/fetch), in order."""

    def __init__(self, url, rung, status=None, headers=None, cookies=None, text="", final_url=None,
                 json_responses=None, error=None, elapsed=0.0, egress="direct"):
        self.url = url
        self.rung = rung
        self.status = status
        self.headers = headers or {}
        self.cookies = cookies or []
        self.text = text or ""
        self.final_url = final_url or url
        self.json = json_responses or []
        self.error = error
        self.elapsed = elapsed
        self.egress = egress
        self.client = rung
        self.verdict, self.vendors, self.markers = "error", [], []

    def judge(self, expect=None):
        if self.error and self.status is None:
            self.verdict, self.vendors, self.markers = "error", [], [self.error[:160]]
        else:
            self.verdict, self.vendors, self.markers = detect.classify(
                self.status, self.headers, self.cookies, self.text, expect)
            # a browser page that rendered data through XHR counts even if the HTML shell is thin
            if self.verdict == "unexpected" and self.json and not expect:
                self.verdict, self.markers = "ok", ["content via XHR"]
        return self

    @property
    def ok(self):
        return self.verdict == "ok"

    def summary(self):
        return {"url": self.url, "final_url": self.final_url, "rung": self.rung, "client": self.client, "egress": self.egress,
                "status": self.status, "verdict": self.verdict, "vendors": self.vendors,
                "markers": self.markers, "bytes": len(self.text), "xhr_json": len(self.json),
                "title": detect.title_of(self.text), "elapsed_s": round(self.elapsed, 2),
                "error": (self.error or "")[:300] or None}


def _proxy(use_proxy):
    uri = os.environ.get("PROXY_URI", "") if use_proxy else ""
    return uri or None


def fetch_plain(url, use_proxy=False, timeout=30):
    import requests
    p = _proxy(use_proxy)
    t = time.time()
    try:
        r = requests.get(url, timeout=timeout, proxies={"http": p, "https": p} if p else None)
        return Page(url, "plain", r.status_code, dict(r.headers), list(r.cookies.keys()), r.text, r.url,
                    elapsed=time.time() - t, egress="proxy" if p else "direct")
    except Exception as e:  # noqa: BLE001
        return Page(url, "plain", error=f"{type(e).__name__}: {e}", elapsed=time.time() - t)


def fetch_headers(url, use_proxy=False, timeout=30, referer=None):
    import requests
    p = _proxy(use_proxy)
    h = dict(CHROME_HEADERS)
    if referer:
        h["Referer"] = referer
    t = time.time()
    try:
        s = requests.Session()
        r = s.get(url, headers=h, timeout=timeout, proxies={"http": p, "https": p} if p else None)
        return Page(url, "headers", r.status_code, dict(r.headers), list(s.cookies.keys()), r.text, r.url,
                    elapsed=time.time() - t, egress="proxy" if p else "direct")
    except Exception as e:  # noqa: BLE001
        return Page(url, "headers", error=f"{type(e).__name__}: {e}", elapsed=time.time() - t)


def fetch_tls(url, use_proxy=False, timeout=30, profiles=("chrome", "safari", "firefox")):
    """curl_cffi with generic aliases, so the newest profile the installed version ships is used."""
    from curl_cffi import requests as creq
    p = _proxy(use_proxy)
    last = None
    for prof in profiles:
        t = time.time()
        try:
            s = creq.Session(impersonate=prof)
            r = s.get(url, timeout=timeout, proxies={"http": p, "https": p} if p else None,
                      headers={"Accept-Language": CHROME_HEADERS["Accept-Language"]})
            page = Page(url, "tls", r.status_code, dict(r.headers), list(s.cookies.keys()), r.text, str(r.url),
                        elapsed=time.time() - t, egress="proxy" if p else "direct")
            page.client = f"curl_cffi:{prof}"
            page.judge()
            if page.ok:
                return page
            last = page
        except Exception as e:  # noqa: BLE001
            last = Page(url, "tls", error=f"{type(e).__name__}: {e}", elapsed=time.time() - t)
            last.client = f"curl_cffi:{prof}"
    return last


def _driver():
    try:
        from patchright.sync_api import sync_playwright
        return sync_playwright, "patchright"
    except ImportError:
        from playwright.sync_api import sync_playwright
        return sync_playwright, "playwright"


def fetch_browser(url, headed=False, use_proxy=False, timeout=60, profile=None, wait_ms=4000,
                  scroll=True, json_match=None, actions=None):
    """Open the page in a real Chrome with a persistent, isolated profile and keep every JSON response.

    The profile lives in ~/.webscrape/browser-profile by default. It is never the user's own Chrome
    profile. Keeping it between runs keeps cookies, so a warmed session survives.
    """
    sync_playwright, driver = _driver()
    prof = pathlib.Path(profile) if profile else DEFAULT_PROFILE
    prof.mkdir(parents=True, exist_ok=True)
    p = _proxy(use_proxy)
    rung = "headed" if headed else "browser"
    captured = []
    main = {}
    t = time.time()
    try:
        with sync_playwright() as pw:
            kw = dict(channel="chrome", headless=not headed, viewport={"width": 1366, "height": 900},
                      locale="pt-BR", no_viewport=False)
            if p:
                kw["proxy"] = {"server": p}
            try:
                ctx = pw.chromium.launch_persistent_context(str(prof), **kw)
            except Exception:  # Chrome not installed: fall back to the bundled Chromium
                kw.pop("channel")
                ctx = pw.chromium.launch_persistent_context(str(prof), **kw)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()

                def on_resp(r):
                    try:
                        ct = r.headers.get("content-type", "")
                        if "json" in ct and r.request.resource_type in ("xhr", "fetch"):
                            if json_match and json_match not in r.url:
                                return
                            if len(captured) < 200:
                                captured.append({"url": r.url, "status": r.status, "data": r.json()})
                    except Exception:  # noqa: BLE001
                        pass
                page.on("response", on_resp)
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
                if resp is not None:
                    main["status"] = resp.status
                    main["headers"] = resp.headers
                page.wait_for_timeout(wait_ms + random.randint(0, 1500))
                for a in actions or []:
                    _act(page, a)
                if scroll:
                    for _ in range(3):
                        page.mouse.wheel(0, random.randint(900, 1600))
                        page.wait_for_timeout(random.randint(500, 1100))
                html = page.content()
                final = page.url
                cookies = [c["name"] for c in ctx.cookies()]
            finally:
                ctx.close()
        pg = Page(url, rung, main.get("status"), main.get("headers"), cookies, html, final, captured,
                  elapsed=time.time() - t, egress="proxy" if p else "direct")
        pg.client = f"{driver}:chrome{'-headed' if headed else ''}"
        return pg
    except Exception as e:  # noqa: BLE001
        return Page(url, rung, error=f"{type(e).__name__}: {e}", elapsed=time.time() - t)


def _act(page, a):
    """Small action language for pages that need a click or typing before data loads."""
    kind = a.get("do")
    if kind == "click":
        page.click(a["selector"], timeout=a.get("timeout", 10000))
    elif kind == "fill":
        page.fill(a["selector"], a["value"])
    elif kind == "press":
        page.keyboard.press(a["key"])
    elif kind == "wait":
        page.wait_for_timeout(int(a.get("ms", 1000)))
    elif kind == "wait_for":
        page.wait_for_selector(a["selector"], timeout=a.get("timeout", 15000))
    page.wait_for_timeout(random.randint(400, 900))


def fetch(url, rung, use_proxy=False, **kw):
    if rung == "plain":
        return fetch_plain(url, use_proxy)
    if rung == "headers":
        return fetch_headers(url, use_proxy, referer=kw.get("referer"))
    if rung == "tls":
        return fetch_tls(url, use_proxy)
    if rung in ("browser", "headed"):
        return fetch_browser(url, headed=(rung == "headed"), use_proxy=use_proxy,
                             profile=kw.get("profile"), json_match=kw.get("json_match"),
                             actions=kw.get("actions"), wait_ms=kw.get("wait_ms", 4000))
    raise ValueError(f"unknown rung {rung!r}; use one of {RUNGS}")


def climb(url, start="plain", stop="headed", expect=None, use_proxy=False, evidence=None, pause=(1.5, 3.5), **kw):
    """Try each rung from `start` to `stop`, cheapest first. Return (winning Page or None, all attempts).

    Every attempt goes to the evidence log, hits and misses alike. A miss is evidence, not waste.
    Proxy rungs are tried only when use_proxy is True and $PROXY_URI is set.
    """
    if RUNGS.index(start) > RUNGS.index(stop):
        start = stop  # the remembered rung sits above the allowed ceiling: respect the ceiling
    order = RUNGS[RUNGS.index(start):RUNGS.index(stop) + 1]
    attempts = []
    for i, rung in enumerate(order):
        page = fetch(url, rung, **kw).judge(expect)
        attempts.append(page)
        if evidence:
            evidence.record(page)
        if page.ok:
            return page, attempts
        if page.verdict in ("login", "not_found"):
            break  # a login is a hard stop and a 404 will not change with a better client
        if page.verdict == "rate_limited":
            time.sleep(min(int(page.headers.get("Retry-After", "30") or 30), 120))
        if i < len(order) - 1:
            time.sleep(random.uniform(*pause))
    if use_proxy and os.environ.get("PROXY_URI"):
        for rung in ("tls", "browser"):
            if rung not in order:
                continue
            page = fetch(url, rung, use_proxy=True, **kw).judge(expect)
            attempts.append(page)
            if evidence:
                evidence.record(page)
            if page.ok:
                return page, attempts
    return None, attempts


def save_json(path, obj):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
