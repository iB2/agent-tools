# web-scraping

A skill and a CLI that get data off websites with the cheapest route that works, prove the values against what a person sees on screen, and leave behind a monitor that keeps collecting on a schedule without a model.

## Install

In Claude Code:

```
/plugin marketplace add iB2/agent-tools
/plugin install web-scraping@agent-tools
```

Then ask for what you want, for example "track the price of these three products and tell me when one drops" or "get every listing from this page into a CSV". Agents that are not Claude Code can follow `skills/web-scraping/SKILL.md`.

## What the agent does

```
intake -> robots.txt -> ladder on the real URL -> diagnose blocks -> find where records live
       -> monitor YAML -> verify against the screen -> baseline run -> schedule -> source card
```

Every request lands in an evidence log with its rung, client, status, verdict, anti-bot vendors and saved body, so every claim the agent makes cites an attempt id.

## The CLI

`python3 -I tools/webscrape <command>`:

| Command | What it does |
|---|---|
| `doctor` | Checks the clients and the browser driver |
| `ladder <url>...` | Climbs plain, headers, tls, browser and headed until one opens the page. `--records` counts the records on it |
| `fetch <url> --rung <rung>` | One request on one rung. `--save` keeps the body and the JSON calls |
| `inspect <url> --rung <rung>` | Lists every structured source on the page and the records in each |
| `monitor run <file>` | One run of a monitor: fetch, extract, diff, store, alert, health |
| `monitor verify <file>` | Renders each source and checks extracted prices against the screen |
| `monitor status`, `events`, `history` | Read the monitor's state |
| `note <run> <kind> <text>` | The agent's journal, citing attempt ids |

The rungs:

| Rung | Client |
|---|---|
| `plain` | `requests` with its default identity |
| `headers` | `requests` with a real Chrome's headers |
| `tls` | `curl_cffi` copying a real browser's TLS and HTTP/2 handshake |
| `browser` | Real Chrome, headless, through patchright (or Playwright), in an isolated profile |
| `headed` | The same Chrome with a window |

Any rung can go through `$PROXY_URI` when the owner approves a proxy.

## Proof: nine Brazilian sites

`examples/br-retail/` monitors nine Brazilian retail and travel sites known for blocking scrapers. It was run from a residential IP in Brazil on 2026-11-29, with no proxy.

| Site | What is collected | Rung | Records | Checked against the screen |
|---|---|---|---|---|
| kabum | Search, laptops | `headers` | 60 | 59/59 |
| mercadolivre | Search, laptops | `headed` | 54 | 54/54 |
| americanas | Search, laptops | `browser` | 12 | 12/12 |
| casasbahia | Home showcases (search stays blocked on every rung) | `headed` | 42 | 40/40 in stock |
| netshoes | Search, sneakers | `headed` | 100 | 96/97 rendered |
| magazineluiza | Search, laptops | `headed` | 41 | 41/41 |
| voeazul | Promo fares, from the content JSON the home page loads | `tls` | 7 | 7/7 on the home page |
| centauro | Catalog from the sitemap. Pages blocked by IP on every rung | `tls` | about 99k | catalog only |
| nike | Catalog from the sitemap, with `lastmod`. Pages blocked by IP | `tls` | about 3.5k | catalog only |

The HTTP rungs matched a well-known public scoreboard of these sites: headers open three, TLS impersonation two more, and the rest need a browser or a different IP. Prices on the two sites blocked by IP need a residential proxy in Brazil.

`verify` caught two wrong fields before any alert went out: a marketplace whose JSON-LD price is the installment total, not the headline price, and a shop whose flash-sale price lives in a different field. Both are fixed in the example and described in `skills/web-scraping/references/extraction.md`.

## Requirements

- Python 3.10+, `requests`, `curl_cffi`, `pyyaml`.
- For the browser rungs, `patchright` (recommended) or `playwright`, and Google Chrome installed.
- `headed` needs a desktop session, or `xvfb-run` on a server.

## Rules

The skill never gets past a login it does not own, a paywall or a CAPTCHA, never reaches an origin server around its CDN, and asks the owner before using unpublished routes or paid proxies. See `skills/web-scraping/references/rules.md`.

## Layout

```
plugins/web-scraping/
  skills/web-scraping/SKILL.md      the playbook the agent follows
  skills/web-scraping/references/   ladder, diagnosis, extraction, routines, rules, source card
  tools/webscrape                   the CLI
  tools/wscrape/                    detect, fetch, extract, evidence, monitor
  examples/br-retail/               the nine-site monitor, its parsers and an alert example
  tests/                            offline tests
```
