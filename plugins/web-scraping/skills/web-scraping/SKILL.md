---
name: web-scraping
description: Get data off any website or web API and, when asked, keep collecting it on a schedule with change alerts. Climbs an extraction ladder from the cheapest request to a real browser, reads anti-bot blocks correctly (WAF or IP block, JS challenge, rate limit, soft block that answers 200), finds where the records really live (the site's own JSON calls, Next.js data, embedded state, JSON-LD, sitemaps), checks extracted values against what a person sees on screen, and turns the result into a monitor (YAML) that runs without a model and reports new items, price drops, removals and broken sources. Use when someone wants to scrape, extract, crawl or monitor data from a website, track prices or listings, watch a page for changes, or fix a scraper that stopped working.
---

# Web scraping

You get data out of websites with the cheapest route that works, prove the data is right, and leave behind a routine that keeps working without you.

`WS` below means `python3 -I ${CLAUDE_PLUGIN_ROOT}/tools/webscrape`. Outside Claude Code, the plugin root is two folders above this file. Run `WS <command> --help` for flags. Run `WS doctor` before the first step.

Read these when a step calls for them:

- `references/ladder.md` when you choose or climb rungs.
- `references/diagnosis.md` when a response is not the content you expected.
- `references/extraction.md` when you look for where the records live.
- `references/routines.md` before you write a monitor file.
- `references/rules.md` before the first request to a new site. It is short. Follow it.
- `references/source-card.md` when you finish with a source.

## The ladder in one screen

| Rung | What it is | Typical reason to climb |
|---|---|---|
| 0. Published data | An official API, an export, open data, a feed, a sitemap | Nothing published carries the records |
| 1. The site's own calls | The JSON the page loads, replayed directly | The calls need a session or a fingerprint |
| `plain` | `requests` with its default identity | 403, 429 or a block page |
| `headers` | The same client with a real Chrome's headers | Still 403, or a challenge page |
| `tls` | `curl_cffi` copying a real browser's TLS and HTTP/2 handshake | JS challenge, or a block that follows the IP |
| `browser` | Real Chrome, headless, isolated profile | Headless gets flagged |
| `headed` | The same Chrome with a window | Edge "Access Denied" on every client |
| proxy | Any rung through `$PROXY_URI`, geo-matched to the site | Out of free options. Ask the owner first, with the cost |

Climb one rung at a time. Each rung costs more and is slower. A deeper URL (search, product) is often more protected than the home page, so test the URL you actually need.

## Steps

1. **Intake.** Pin down five things before any request: the URL or site, the exact fields wanted, how many records, how often, and where results or alerts go. If the owner gave a goal ("tell me when prices drop"), turn it into fields and rules yourself and say what you assumed.

2. **Read the rules.** Read `references/rules.md`. Fetch `robots.txt` with `WS fetch <site>/robots.txt --rung tls` and note what it disallows.

3. **Climb on the real target.** Run `WS ladder <url> --records`. It tries every rung from `plain` up, logs each attempt to a run folder, and reports which rung opened the page and how many records it saw. Read the trail (`rung:status:verdict`), not just the last line.

4. **When it is stuck, diagnose before escalating.** Follow `references/diagnosis.md`. Look for the routes the page itself uses (its JSON calls, content endpoints), then published routes (sitemaps, feeds, exports). A route the site did not publish needs the owner's approval. Never report a target as impossible. Report `stuck` with the evidence ids for every family you tried.

5. **Find where the records live.** Run `WS inspect <url> --rung <rung that opened it>`. It lists every structured source on the page (XHR JSON, `__NEXT_DATA__`, embedded state, script assignments, JSON-LD) and the records found in each. Choose the source the site's own UI renders from. Use a declarative `extract:` spec when one path covers it, and a short parser file when it does not (`references/extraction.md`).

6. **Prove the values.** Write the monitor, then run `WS monitor verify <monitor.yaml>`. It renders each source the way a person sees it and checks that the extracted prices are the ones on screen. Do not go on while any source shows `WEAK`. A wrong field looks healthy forever. In testing, this step caught the installment total being stored as the price and a flash-sale price being missed.

7. **Baseline and schedule.** `WS monitor run <monitor.yaml>`. The first run records a baseline and sends no item alerts. Run it a second time to confirm diffs work. Then give the owner the scheduler line for their system (`references/routines.md`). Exit code 0 means healthy, 1 degraded and 2 failed, so any scheduler can alert on it.

8. **Leave a source card.** For each source, write a card in the owner's own folder (never inside this plugin) with the template in `references/source-card.md`: the rung that worked, the data path, the traps, the anti-bot seen and the date. The next agent starts from it.

## When a monitor breaks

The run marks a source `failed` (no rung opened it, fewer records than `min_records`, parser error) or `degraded` (half the usual count), and alerts `source_failed`. To repair:

1. Read the source card and the failing run's `attempts.jsonl` (path in `state/health.json`).
2. `WS ladder <url> --start <last good rung>` to see whether the block moved.
3. If the page opens but records are gone, the layout changed. Rebuild the parser offline from the saved body (`evidence.replay`). The bodies are kept for this.
4. Run `verify`, then a normal run. A `source_recovered` event closes it. Update the card with what changed.

## Evidence

Every request lands in `attempts.jsonl` with its rung, client, status, verdict, anti-bot vendors and a saved body. Write your own reasoning with `WS note <run> PLAN|DOING|FOUND|STUCK "<text>" --cite <attempt id>`. Every claim you report cites attempt ids. A claim without one is reported as not verified.

## Hard limits

- Never get past a login you do not own, a paywall or a CAPTCHA. Report what sits behind it.
- Never reach the origin server around its CDN.
- Paid proxies and unblockers only with the owner's yes and a spend cap per monitor.
- Keep the pace slow and random. One run per source per schedule tick. No bursts at a protected site from the owner's own IP.
