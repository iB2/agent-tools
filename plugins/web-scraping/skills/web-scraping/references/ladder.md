# The extraction ladder

Cheapest first. Each rung up adds cost, time and ban risk. Climb only when the rung below failed on the URL you actually need.

## Before the HTTP rungs

**Published data.** An official API, a bulk export, an open-data portal, an RSS or Atom feed, a sitemap. If it carries the records, stop here. A sitemap with `<lastmod>` is enough to monitor a catalog (new, removed and updated pages) even when every page behind it is walled off.

**The site's own calls.** Modern pages load their records as JSON. A content endpoint the page calls is often lighter and less protected than the page itself. Open the page once in `browser` or `headed`, list its JSON responses with `WS inspect`, then try the useful one directly with `WS fetch <json url> --rung tls`.

## The HTTP rungs

| Rung | Client | What it fixes |
|---|---|---|
| `plain` | `requests`, default identity (`python-requests/x.y`) | Nothing. It is the baseline that shows whether the site checks at all |
| `headers` | `requests` with a real Chrome's `User-Agent`, `Accept`, `Accept-Language` and `Sec-Fetch-*` | Sites that only check what you say you are |
| `tls` | `curl_cffi` with `impersonate="chrome"`, then `safari`, then `firefox` | Sites that check how you connect. Python's TLS handshake offers a different cipher list and speaks HTTP/1.1, so the server knows it is Python before it reads a header. `curl_cffi` copies a real browser's handshake and speaks HTTP/2 |

Use the generic aliases (`chrome`), not a pinned old version. A stale profile starts to look odd as real browsers move on.

## The browser rungs

| Rung | What it is | What it fixes |
|---|---|---|
| `browser` | Real Chrome (`channel="chrome"`), headless, driven by patchright when installed, Playwright otherwise | Sites whose anti-bot runs JavaScript in the page and mints a cookie (for example Akamai's `_abck`) |
| `headed` | The same with a window | Sites that score headless tells. On several sites `browser` got 403 and `headed` got 200 |

The profile lives in `~/.webscrape/browser-profile`, isolated from the owner's own browser. It persists between runs, so a warmed session survives.

Use a browser to get the page or its tokens, not to drive every record. When the records come from a JSON call that works with the browser's cookies, harvest the cookies once and replay the call with `curl_cffi`.

## Proxy

Any rung can go out through `$PROXY_URI` (`WS ladder --proxy`). Use it when the block follows the IP: the same edge "Access Denied" on every client, a fresh browser profile included. Match the proxy country to the site. A residential IP in the site's own country is the usual fix. Ask the owner before spending, say the cost per request, and set a cap.

## Worked example: nine Brazilian retail and travel sites (tested 2026-11-29)

Residential IP in Brazil, no proxy. The `plain`, `headers` and `tls` columns are one request each to the home page. The `browser` and `headed` columns are the page holding the data (search or listing), tried only where the HTTP rungs failed there. A blank cell was not needed.

| Site | plain | headers | tls | browser | headed | What opened the data |
|---|---|---|---|---|---|---|
| kabum | 403 | 200 | 200 | | | `headers` on the search page. Records in `__NEXT_DATA__`, as a JSON string |
| mercadolivre | 403 | 200 | 200 | 403 | 200 | `headed` on the search page. Records in a script assignment |
| americanas | 429 | 200 | 200 | 200 | | `browser`. Records from the page's GraphQL call |
| casasbahia | 403 | 403 | 200 | 403 | 200 | Home opened on `tls`. The search page stayed 403 on every rung. Home showcases on `headed`, from the first-party recommendations API |
| netshoes | 403 | 403 | 200 | 403 | 200 | Home on `tls`, search challenged on `tls`, search on `headed` |
| centauro | 403 | 403 | 403 | 403 | 403 | Edge "Access Denied" on every rung, fresh profile included. Sitemap open on `tls` (about 99k product URLs) |
| nike | 403 | 403 | 403 | 403 | 403 | Same as centauro. Sitemap open on `tls` (about 3.5k products with `lastmod`) |
| voeazul | 403 | 403 | 200* | 403 | 200 | *A 200 that was an Akamai behavioral challenge. The page's own content JSON opened on `tls` with the promo fares |
| magazineluiza | 403 | 403 | 403 | 403 | 200 | `headed`. Records in `__NEXT_DATA__` |

Six of the nine showed Akamai fingerprints. The same vendor gave different results per site, because each site sets its own rules. Prices for the two sites blocked by IP need a proxy rung. Everything else needed no money.
