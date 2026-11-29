"""Read a response and say what it is: real content, a rate limit, a WAF block or a JS challenge.

Every rule here looks at three things a vendor leaks: response headers, cookies and the body.
A status code alone is never trusted. A 200 can be a challenge page and a 403 can carry data.
"""
import re

# vendor -> (cookie name prefixes, header name prefixes, body markers)
VENDORS = {
    "akamai": (("_abck", "bm_sz", "ak_bmsc", "bm_sv", "bm_mi", "sec_cpt"),
               ("akamai-grn", "x-akamai", "akamai-"),
               ("/_sec/cp_challenge", "bm-verify", "ak_bmsc", "sec-if-cpt-container", "scf-akamai", "/akam/")),
    "cloudflare": (("__cf_bm", "cf_clearance", "__cflb", "_cfuvid"),
                   ("cf-ray", "cf-mitigated", "cf-cache-status"),
                   ("just a moment", "cf-chl", "challenge-platform", "attention required! | cloudflare")),
    "datadome": (("datadome",),
                 ("x-datadome", "x-dd-b"),
                 ("captcha-delivery.com", "geo.captcha-delivery", "datadome")),
    "perimeterx": (("_px3", "_pxhd", "_pxvid", "_px2", "pxcts"),
                   ("x-px",),
                   ("px-captcha", "perimeterx", "press & hold", "human challenge")),
    "imperva": (("incap_ses", "visid_incap", "___utmvc", "nlbi_"),
                ("x-iinfo", "x-cdn"),
                ("incapsula incident", "_incapsula_resource")),
    "kasada": ((), ("x-kpsdk",), ("kpsdk", "ips.js")),
    "aws-waf": (("aws-waf-token",), ("x-amzn-waf",), ("awswaf", "aws-waf-token")),
}

# body markers that mean "this page is an obstacle, not the content"
CHALLENGE_MARKERS = (
    "just a moment", "checking your browser", "enable javascript and cookies", "cf-chl",
    "/_sec/cp_challenge", "bm-verify", "sec-if-cpt-container", "behavioral-content", "captcha-delivery.com", "px-captcha", "press & hold",
    "pardon our interruption", "please verify you are a human", "verify you are human",
    "_incapsula_resource", "are you a robot", "não sou um robô", "unusual traffic",
)
BLOCK_MARKERS = (
    "access denied", "you don't have permission to access", "sorry, you have been blocked",
    "request blocked", "error 1020", "acesso negado", "reference #", "the requested url was rejected",
)
EMBEDDED_DATA = re.compile(r"application/(ld\+)?json|__NEXT_DATA__|__NUXT__|window\.__[A-Za-z]", re.I)
LOGIN_MARKERS = ("type=\"password\"", "type='password'")


def _lower_headers(headers):
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def vendors(headers, cookies, body):
    """Return the anti-bot vendors whose fingerprints appear in this response, strongest first."""
    h = _lower_headers(headers)
    names = [str(c).lower() for c in (cookies or [])]
    server = h.get("server", "").lower()
    low = (body or "")[:200000].lower()
    found = []
    for v, (cks, hdrs, marks) in VENDORS.items():
        score = 0
        score += 2 * sum(1 for c in names if c.startswith(cks)) if cks else 0
        score += 2 * sum(1 for k in h if k.startswith(hdrs)) if hdrs else 0
        score += sum(1 for m in marks if m in low)
        if v == "akamai" and "akamaighost" in server:
            score += 2
        if v == "cloudflare" and server == "cloudflare":
            score += 1
        if score:
            found.append((score, v))
    return [v for _, v in sorted(found, reverse=True)]


def title_of(body):
    m = re.search(r"<title[^>]*>(.*?)</title>", body or "", re.I | re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip()[:120] if m else ""


def visible_text_len(body):
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", body or "")
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return len(re.sub(r"\s+", " ", t).strip())


def classify(status, headers, cookies, body, expect=None):
    """Return (verdict, vendors, markers).

    verdict is one of:
      ok            real content (and `expect` matched, when given)
      challenge     a JS or CAPTCHA challenge page. A real browser or a solver is the next move
      blocked       a WAF or IP block. A different IP or a slower pace is the next move
      rate_limited  429. Slow down and honor Retry-After before anything else
      login         the content sits behind a login. Hard stop
      not_found     404 or 410
      error         5xx without vendor markers, or no response at all
      unexpected    200 without challenge markers, but `expect` did not match
    """
    low = (body or "")[:300000].lower()
    vs = vendors(headers, cookies, body)
    # "small" means little visible text AND no data shipped for the app. A Next.js page can have
    # almost no visible text in the raw HTML and still carry every record in __NEXT_DATA__.
    small = visible_text_len(body) < 1500 and not EMBEDDED_DATA.search(body or "")
    marks = [m for m in CHALLENGE_MARKERS if m in low]
    bmarks = [m for m in BLOCK_MARKERS if m in low] if small else []
    if status is None:
        return "error", vs, []
    if status == 429:
        return "rate_limited", vs, marks
    if status in (404, 410):
        return "not_found", vs, marks
    if marks and (small or status >= 400):
        return "challenge", vs, marks
    if status in (401, 403, 405, 406, 418, 451) or (status >= 400 and vs):
        return ("challenge" if marks else "blocked"), vs, marks + bmarks + [f"http {status}"]
    if status >= 500:
        return "error", vs, marks
    if bmarks and small:
        return "blocked", vs, bmarks
    if small and any(m in low for m in LOGIN_MARKERS):
        return "login", vs, ["password field"]
    if expect:
        if not re.search(expect, body or "", re.I):
            return "unexpected", vs, ["expect did not match"]
    elif small:
        # a near-empty 200 with no embedded data is a shell or a soft block, not content
        return "unexpected", vs, ["near-empty page"]
    return "ok", vs, []
