# Routines: a monitor that runs without you

A monitor is one YAML file. `WS monitor run <file>` fetches every source, turns pages into records, compares them with the last run, stores the history and sends events. No model is called during a run, so a daily run costs nothing but requests.

## The file

```yaml
name: shop-watch               # also the SQLite file name
state: ./state                 # database, health.json and run evidence live here
pace: [3, 7]                   # random seconds between sources
track: [price, name]           # fields compared between runs (any key, also keys stored with keep)
track_removed: true            # emit "removed" when an item disappears from a full listing
rules:
  price_drop_pct: 5            # price_drop only when the drop is at least 5%
  price_rise_pct: 5
alerts:
  command: python notify.py    # receives the events as JSON on stdin
  webhook: https://example.com/hook   # or a JSON POST
  on: [new, price_drop, price_rise, removed, returned, source_failed, source_recovered]
heartbeat:
  command: python beat.py      # receives health.json on stdin after every run

sources:
  - name: shop-search
    url: https://www.example.com/search?q=headphones   # or urls: [a, b] to merge several pages
    rung: tls                  # where to start. Later runs start from the last rung that worked
    max_rung: headed           # the highest rung allowed
    proxy: false               # true adds proxy attempts through $PROXY_URI
    min_records: 10            # fewer than this is a failure (layout change or soft block)
    expect: "headphones"       # optional regex the real page must contain
    track: [price]             # per-source override
    track_removed: false       # per-source override, for rotating showcases
    extract: {...}             # see extraction.md, or:
    parser: parsers/shop.py
```

The alert channel and the heartbeat belong to the owner. The engine only pipes JSON. A chat bot, an e-mail script, a webhook into an automation tool or a note in a notes app all fit.

## Events

| Event | When |
|---|---|
| `baseline` | First successful run of a source. No item events are sent for it |
| `new` | An id not seen before |
| `price_drop` / `price_rise` | A tracked price moved by at least the rule's percent |
| `changed` | Another tracked field changed |
| `removed` | A previously present item is missing from a full listing. Skipped when this run returned fewer than 80% of the previous items, so a partial page does not fake removals |
| `returned` | A removed item is back |
| `source_failed` | No rung opened the page, a parser error, or fewer records than `min_records` |
| `source_recovered` | A source works again after failures |

## Reading events honestly

- On a search or listing page, `removed` means "left these results", not "taken off the site". Search rankings shuffle between runs. In testing, a sneaker search swapped 9 of 100 items in 15 minutes. Say "left the results" in alerts for search sources, or set `track_removed: false` and watch product pages for real delistings.
- On a marketplace, the featured seller can change, and the price with it. A laptop went from 3959.10 to 7000.00 between two runs because a different seller took the featured slot. Track the seller field next to the price so the alert explains itself.
- A large drop can be a pricing mistake on the site. The monitor reports what the site serves. That is often exactly what the owner wants to hear about fast.
- A field added to `track` after the baseline fills in silently on the next run. It does not fire a change for every item.

## Health

After every run, `state/health.json` holds the status of each source (`ok`, `degraded`, `failed`), its rung, record count, note and the run's evidence folder. A source is `degraded` when it returns less than half its median count over the last five good runs.

The exit code is the worst status: 0 ok, 1 degraded, 2 failed. Schedulers alert on non-zero exits. A heartbeat command can also forward `health.json` to whatever the owner watches. A scheduled job cannot report its own death, so the owner's checker should also alert when `health.json` gets old.

## Commands

```
WS monitor run <file> [--source name] [--dry-run]
WS monitor verify <file> [--source name]
WS monitor status <file>
WS monitor events <file> [--since 2026-01-01] [--limit 50]
WS monitor history <file> --id <record id>
```

## Scheduling

Give the owner one line for their system and let them run it.

- Linux or macOS cron, daily at 07:10: `10 7 * * * cd /path/to/monitor && python3 -I <plugin>/tools/webscrape monitor run shop.yaml >> run.log 2>&1`
- Windows Task Scheduler: `schtasks /Create /SC DAILY /ST 07:10 /TN "shop-watch" /TR "cmd /c cd /d C:\path\to\monitor && python -I <plugin>\tools\webscrape monitor run shop.yaml >> run.log 2>&1"`

Browser rungs need a desktop session for `headed`. On a server, run it under a virtual display (`xvfb-run`).

## How often

Once a day suits most listings. Hourly is the most a single source should get from a home IP, and only for sites that opened on cheap rungs. A site that needed `headed` should not be hit more than a few times a day.
