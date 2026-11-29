# Reading a response before you react to it

The status code is the least reliable part of a response. A 200 can be a challenge page and a 403 says nothing about the JSON calls behind it. `WS` classifies every attempt from headers, cookies and body together. This file says what each verdict means and what to do next.

## Verdicts

| Verdict | What it means | Next move |
|---|---|---|
| `ok` | Real content, or `--expect` matched | Extract |
| `blocked` | A WAF or IP block. Body says "Access Denied", "Reference #", "you have been blocked" | A different IP, or a slower pace, or another route. A better client will not help if a real browser with a fresh profile also gets it |
| `challenge` | A JS or behavioral challenge ("Checking your browser", Akamai `sec-if-cpt-container`, DataDome `captcha-delivery.com`, PerimeterX "Press & Hold") | A real browser, `headed` if headless fails. Never a CAPTCHA solver without the owner's yes |
| `rate_limited` | 429 | Slow down. Honor `Retry-After`. Do not spend money before pacing |
| `login` | The content sits behind a login | Hard stop, unless it is the owner's own account and their own data |
| `unexpected` | 200, but near-empty with no embedded data, or `--expect` did not match | A JS shell (use a browser) or a soft block. Read the saved body |
| `not_found` | 404 or 410 | Check the URL. A better client will not change it |

## Telling WAF from challenge

They both often arrive as 403. The fixes are opposite.

| Signal | WAF or IP block | JS challenge |
|---|---|---|
| Body | "Access Denied", a reference number, an error page from the CDN | A small page full of script, a spinner, a puzzle |
| Fresh browser profile helps | No | Often |
| Real browser helps | Only from a different IP | Yes |

Test it cheaply. Open the URL once in `headed` with a brand new profile. If it is still "Access Denied", the block follows the IP. Stop hitting that site from this IP and move to other routes or a proxy.

## Anti-bot fingerprints

`WS` names the vendor from cookies, headers and body markers:

| Vendor | Cookies | Headers | Body |
|---|---|---|---|
| Akamai | `_abck`, `bm_sz`, `ak_bmsc`, `bm_sv` | `akamai-grn`, `Server: AkamaiGHost` | `/_sec/cp_challenge`, `sec-if-cpt-container`, `/akam/` |
| Cloudflare | `__cf_bm`, `cf_clearance` | `cf-ray`, `cf-mitigated` | "Just a moment", `cf-chl` |
| DataDome | `datadome` | `x-datadome` | `captcha-delivery.com` |
| PerimeterX / HUMAN | `_px3`, `_pxhd`, `_pxvid` | | `px-captcha`, "Press & Hold" |
| Imperva | `incap_ses`, `visid_incap` | `x-iinfo` | "Incapsula incident" |
| Kasada | | `x-kpsdk-*` | `ips.js` |
| AWS WAF | `aws-waf-token` | `x-amzn-waf-*` | `awswaf` |

A vendor's presence does not mean a block. Most protected sites serve real pages with these cookies set. What matters is the verdict.

## Routes to try when the page is stuck

Rules attach to routes, not to data. Work through these families and log each attempt.

1. **Calls the page makes.** Its JSON or GraphQL calls, content endpoints (CMS models like `*.model.json`), Next.js data routes. Open the page once in a browser and list them with `WS inspect`. These are the site's own API and need no special approval.
2. **Published surfaces.** `robots.txt`, `sitemap*.xml`, feeds, oEmbed, print views, exports linked from the page. On two sites in testing, every page was blocked by IP while the sitemaps answered 200.
3. **Other pages of the same site.** The home page may open where search does not, and the reverse. A page that loads the same records (category, showcase, recommendations) can stand in for a blocked one. Say what changed in the scope.
4. **Unpublished variants.** Suffix tricks (`.json`, `.js`), unlinked endpoints, other hosts or API versions, paths that `robots.txt` disallows. These need the owner's explicit approval before production use.
5. **A different IP.** A proxy in the site's country. Owner's approval and a spend cap.
6. **Asking.** An official API key or a data request. Draft it for the owner to send.

## Stuck, never impossible

You may report `stuck` when every family above has an attempt id or a written reason why it does not apply. Report what is reachable as `best_partial` (for example the catalog from the sitemap without prices) and what it would take to get the rest (for example a residential proxy in Brazil). "Blocked" and "impossible" are the owner's call, made after reading your stuck report.

## Traps seen in testing

- Cheap rungs can make the expensive ones harder. Some edges remember a bad client for a while. When you already know a site needs a browser, start the monitor at that rung (`rung: headed`) instead of climbing every run.
- `headers` returning 200 on a home page proves nothing about its search page. Always test the page you need.
- A 200 with 2 KB of script and an Akamai logo is a challenge, not content.
