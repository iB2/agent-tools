# Changelog

## 0.3.0

web-scraping, the first release:

- `ladder` climbs from a plain request to a headed real browser on each URL and logs every attempt with its verdict, anti-bot vendors and saved body.
- `inspect` lists every structured source on a page (JSON calls, Next.js data, embedded state, script assignments, JSON-LD) and the records in each.
- `monitor run` turns a YAML file into a routine without a model: SQLite history, events for new items, price drops and rises, removals, returns and broken sources, alerts by command or webhook, and a health file with exit codes.
- `monitor verify` renders each source like a person sees it and checks the extracted prices against the screen.
- The `br-retail` example monitors nine Brazilian retail and travel sites.

## 0.2.1

voiced-deck:

- `asr` transcribes in the language of `performance.json`. It used to force English, so a pt-BR deck came back translated to English and every line was flagged. Other languages default to the multilingual `small` model.

## 0.2.0

voiced-deck:

- `doctor` checks every requirement and prints the fix for your OS.
- `setup` installs what is safe to install and prints the rest.
- `pack-single` writes one self-contained HTML with the voice embedded, so the deck plays wherever it is opened. `--bitrate` shrinks it with ffmpeg.

## 0.1.0

voiced-deck: the first release. The deck engine and template, the CLI from script to render, the presenter tests, the PNG-packed delivery and the Hivewise demo.
