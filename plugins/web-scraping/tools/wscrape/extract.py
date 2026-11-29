"""Pull data out of a page without writing selectors first.

Order of preference, cheapest and most stable first:
  1. JSON the page loaded through XHR/fetch (the site's own API)
  2. data embedded for the app: __NEXT_DATA__, __NUXT__, window.__*STATE__, inline JSON scripts
  3. structured data published for search engines: JSON-LD, then OpenGraph
  4. HTML selectors, only when none of the above carries the records
"""
import html as htmlmod
import json
import re

_SCRIPT_JSON = re.compile(r'<script[^>]*type=["\']application/(?:ld\+)?json["\'][^>]*>(.*?)</script>', re.I | re.S)
_LDJSON = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_NEXT = re.compile(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.I | re.S)
_STATE = re.compile(r'window\.(__[A-Z0-9_]+__|__[A-Za-z0-9_]+)\s*=\s*', re.S)


def _loads(s):
    s = s.strip().rstrip(";")
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        try:
            return json.loads(htmlmod.unescape(s))
        except Exception:  # noqa: BLE001
            return None


def jsonld(html):
    out = []
    for m in _LDJSON.finditer(html or ""):
        d = _loads(m.group(1))
        if d is None:
            continue
        if isinstance(d, dict) and "@graph" in d:
            out.extend(d["@graph"])
        elif isinstance(d, list):
            out.extend(d)
        else:
            out.append(d)
    return out


def next_data(html):
    m = _NEXT.search(html or "")
    return _loads(m.group(1)) if m else None


def _balanced(text, start):
    """Return the JSON object or array that starts at text[start], respecting strings."""
    open_c = text[start]
    close_c = {"{": "}", "[": "]"}.get(open_c)
    if not close_c:
        return None
    depth, i, in_str, esc = 0, start, False, False
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    return None


def window_state(html):
    """window.__SOMETHING__ = {...} assignments, as a dict name -> parsed JSON."""
    out = {}
    for m in _STATE.finditer(html or ""):
        j = m.end()
        while j < len(html) and html[j] in " \t\r\n":
            j += 1
        if j < len(html) and html[j] in "{[":
            raw = _balanced(html, j)
            d = _loads(raw) if raw else None
            if d is not None:
                out[m.group(1)] = d
        elif html.startswith("JSON.parse(", j):
            q = html[j + 11]
            end = html.find(q + ")", j + 12)
            if q in "\"'" and end > 0:
                try:
                    d = json.loads(json.loads(q + html[j + 12:end] + q) if q == '"' else html[j + 12:end])
                    out[m.group(1)] = d
                except Exception:  # noqa: BLE001
                    pass
    return out


_SCRIPT_BODY = re.compile(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", re.I | re.S)
_ASSIGN = re.compile(r"^\s*(?:var\s+|let\s+|const\s+)?([A-Za-z_$][\w$]*(?:\.[\w$]+)*)\s*=\s*(?=[\[{])")


def script_assignments(html, min_size=2000):
    """`<script>name.path = {...}</script>` blocks that are not window.__X__ (for example a renderer
    context like `_n.ctx.r = {...}`). Returns name -> parsed JSON for objects of a useful size."""
    out = {}
    for m in _SCRIPT_BODY.finditer(html or ""):
        body = m.group(1)
        a = _ASSIGN.match(body)
        if not a or a.group(1).startswith("window.__"):
            continue
        raw = _balanced(body, a.end())
        if raw and len(raw) >= min_size:
            d = _loads(raw)
            if d is not None:
                out[a.group(1)] = d
    return out


def inline_json(html):
    """Every application/json script block (Next.js, Nuxt, Apollo and friends often ship data this way)."""
    out = []
    for m in _SCRIPT_JSON.finditer(html or ""):
        d = _loads(m.group(1))
        if d is not None:
            out.append(d)
    return out


def opengraph(html):
    out = {}
    for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](og:[^"\']+|product:[^"\']+)["\'][^>]+content=["\']([^"\']*)', html or "", re.I):
        out[m.group(1)] = htmlmod.unescape(m.group(2))
    return out


def decode_nested(o, depth=0):
    """Some apps ship JSON as a string inside JSON (KaBuM's pageProps.data, Apollo caches, CMS blobs).
    Parse those strings in place so the record finder can walk them."""
    if depth > 12:
        return o
    if isinstance(o, dict):
        return {k: decode_nested(v, depth + 1) for k, v in o.items()}
    if isinstance(o, list):
        return [decode_nested(v, depth + 1) for v in o]
    if isinstance(o, str) and len(o) > 40 and o[:1] in "{[" and o[-1:] in "}]":
        try:
            return decode_nested(json.loads(o), depth + 1)
        except ValueError:
            return o
    return o


def all_sources(page):
    """Everything structured on a Page, labelled by where it came from."""
    src = []
    for i, r in enumerate(getattr(page, "json", []) or []):
        src.append((f"xhr[{i}] {r['url'][:100]}", r["data"]))
    nd = next_data(page.text)
    if nd is not None:
        src.append(("__NEXT_DATA__", decode_nested(nd)))
    for k, v in window_state(page.text).items():
        src.append((f"window.{k}", v))
    for i, d in enumerate(inline_json(page.text)):
        src.append((f"script-json[{i}]", d))
    for k, v in script_assignments(page.text).items():
        src.append((f"assign:{k}", v))
    return src


# ---- generic record finder -------------------------------------------------------------

NAME_KEYS = ("name", "title", "productName", "nome", "titulo", "description")
PRICE_KEYS = ("price", "preco", "salePrice", "sellingPrice", "bestPrice", "priceWithDiscount", "lowPrice",
              "finalPrice", "valor", "amount", "Price", "listPrice", "offerPrice", "value")
ID_KEYS = ("id", "sku", "productId", "code", "codigo", "itemId", "productID", "skuId", "@id", "url")
URL_KEYS = ("url", "link", "href", "permalink", "friendlyName", "slug", "path", "uri")


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = re.sub(r"[^\d,.\-]", "", v)
        if not s or not re.search(r"\d", s):
            return None
        if "," in s and "." in s:
            s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
        elif "," in s:
            s = s.replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return None
    if isinstance(v, dict):
        for k in ("value", "amount", "price", "best", "sellingPrice"):
            if k in v:
                return _num(v[k])
    return None


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return k, d[k]
    return None, None


def _price_of(d, depth=0):
    k, v = _first(d, PRICE_KEYS)
    n = _num(v) if k else None
    if n is not None:
        return n
    if depth < 2:
        for key in ("offers", "price", "prices", "priceRange", "sellers", "commertialOffer", "pricing", "items"):
            sub = d.get(key)
            if isinstance(sub, list) and sub and isinstance(sub[0], dict):
                sub = sub[0]
            if isinstance(sub, dict):
                n = _price_of(sub, depth + 1)
                if n is not None:
                    return n
    return None


def looks_like_record(d):
    if not isinstance(d, dict):
        return False
    _, name = _first(d, NAME_KEYS)
    return isinstance(name, str) and 3 <= len(name) <= 300 and _price_of(d) is not None


WRAPPERS = ("node", "item", "product", "productData", "data", "attributes", "_source")


def _unwrap(x):
    """GraphQL edges ({node: {...}}), search hits ({_source: {...}}) and friends wrap each record."""
    for _ in range(2):
        if isinstance(x, dict) and not looks_like_record(x):
            inner = next((x[k] for k in WRAPPERS if isinstance(x.get(k), dict)), None)
            if inner is None:
                break
            x = inner
    return x


def find_records(obj, min_group=3, max_depth=14):
    """Walk any JSON tree and return the largest list of sibling objects that look like records
    (a name plus a price). Good first pass on search and listing pages of shops, portals and feeds."""
    best = []

    def walk(o, depth):
        nonlocal best
        if depth > max_depth:
            return
        if isinstance(o, list):
            recs = [u for u in (_unwrap(x) for x in o) if looks_like_record(u)]
            if len(recs) >= min_group and len(recs) > len(best):
                best = recs
            for x in o[:500]:
                walk(x, depth + 1)
        elif isinstance(o, dict):
            vals = list(o.values())
            recs = [x for x in vals if looks_like_record(x)]
            if len(recs) >= min_group and len(recs) > len(best):
                best = recs
            for v in vals:
                walk(v, depth + 1)
    walk(obj, 0)
    return best


def normalize(rec, base_url=""):
    """Map a raw record to {id, name, price, url} plus the raw keys, without losing the original."""
    _, name = _first(rec, NAME_KEYS)
    _, rid = _first(rec, ID_KEYS)
    _, url = _first(rec, URL_KEYS)
    if not url and isinstance(rec.get("offers"), (dict, list)):
        off = rec["offers"][0] if isinstance(rec["offers"], list) and rec["offers"] else rec["offers"]
        url = off.get("url") if isinstance(off, dict) else None
    if rid is None and isinstance(url, str):
        rid = url.split("?")[0].rstrip("/")
    if isinstance(url, str) and url.startswith("/") and base_url:
        from urllib.parse import urljoin
        url = urljoin(base_url, url)
    return {"id": str(rid if rid is not None else name), "name": name, "price": _price_of(rec),
            "url": url if isinstance(url, str) else None}


def _quality(recs, label, host):
    """Score a candidate list: more records, more product-like keys, first-party source, sane prices."""
    if not recs:
        return 0.0
    def has(r, keys):
        return any(k in r and r[k] not in (None, "", [], {}) for k in keys)
    n = len(recs)
    q = 1.0
    q += sum(has(r, ID_KEYS) for r in recs) / n
    q += sum(has(r, URL_KEYS) or "offers" in r for r in recs) / n
    q += sum(has(r, ("image", "images", "thumbnail", "imageUrl", "img")) for r in recs) / n
    names = [r.get(_first(r, NAME_KEYS)[0]) for r in recs]
    q += sum(isinstance(x, str) and len(x) >= 15 for x in names) / n
    if label.startswith("xhr") and host and host not in label:
        q *= 0.5  # third-party widgets (reviews, ads, recommendations) are rarely the listing
    return n * q


def best_records(page, min_group=3):
    """Try every structured source on the page and return (source label, records) for the most
    product-like list. A first pass for recon: always check a few records against the visible page."""
    from urllib.parse import urlparse
    host = urlparse(page.final_url or page.url).netloc.replace("www.", "")
    best_label, best, best_q = None, [], 0.0
    for label, data in all_sources(page):
        recs = find_records(data, min_group)
        q = _quality(recs, label, host)
        if q > best_q:
            best_label, best, best_q = label, recs, q
    if not best:
        items = []
        for d in jsonld(page.text):
            if isinstance(d, dict) and d.get("@type") == "ItemList":
                for el in d.get("itemListElement", []):
                    it = el.get("item", el) if isinstance(el, dict) else None
                    if looks_like_record(it):
                        items.append(it)
            elif looks_like_record(d):
                items.append(d)
        if len(items) >= min_group:
            best_label, best = "json-ld", items
    return best_label, best


# ---- explicit paths, for monitors that pin where the records live ----------------------

def get_path(obj, path):
    """Tiny path language: "a.b[0].c", "a.b[*].c" (fans out), "a.b[-1]". Returns a list of matches."""
    import re as _re
    cur = [obj]
    for part in [p for p in _re.split(r"\.(?![^\[]*\])", path) if p]:
        m = _re.fullmatch(r"([^\[]*)((?:\[[^\]]*\])*)", part)
        key, idxs = m.group(1), _re.findall(r"\[([^\]]*)\]", m.group(2))
        nxt = []
        for c in cur:
            v = c.get(key) if (key and isinstance(c, dict)) else (c if not key else None)
            if v is None:
                continue
            vals = [v]
            for ix in idxs:
                out = []
                for x in vals:
                    if not isinstance(x, list):
                        continue
                    if ix == "*":
                        out.extend(x)
                    else:
                        try:
                            out.append(x[int(ix)])
                        except (ValueError, IndexError):
                            pass
                vals = out
            nxt.extend(vals)
        cur = nxt
    return cur


def first_path(obj, path, default=None):
    r = get_path(obj, path)
    return r[0] if r else default
