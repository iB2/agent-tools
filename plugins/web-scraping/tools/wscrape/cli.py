"""webscrape: the ladder, the evidence log and the routine engine in one CLI. Run with --help."""
import argparse
import datetime as dt
import json
import os
import pathlib
import sys

from . import evidence, extract, fetch

HOME = pathlib.Path(os.environ.get("WEBSCRAPE_HOME", pathlib.Path.home() / ".webscrape"))


def _run_dir(arg):
    if arg:
        return pathlib.Path(arg)
    return HOME / "runs" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def cmd_ladder(a):
    """Climb the ladder for each URL and print which rung opened it."""
    ev = evidence.Evidence(_run_dir(a.run))
    rows = []
    for url in a.urls:
        win, attempts = fetch.climb(url, start=a.start, stop=a.stop, expect=a.expect, use_proxy=a.proxy,
                                    evidence=ev, json_match=a.json_match)
        trail = " > ".join(f"{p.rung}:{p.status or '-'}:{p.verdict}" for p in attempts)
        vendors = sorted({v for p in attempts for v in p.vendors})
        rec_label, recs = extract.best_records(win) if (win and a.records) else (None, [])
        rows.append({"url": url, "opened_by": win.rung if win else None,
                     "evidence": [getattr(p, "evidence_id", None) for p in attempts],
                     "vendors": vendors, "trail": trail,
                     "records": len(recs), "records_from": rec_label})
        print(f"{'OK ' if win else 'STUCK'} {url}\n    {trail}\n    vendors={vendors} records={len(recs)} from={rec_label}",
              flush=True)
    out = ev.dir / "ladder.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nevidence: {ev.dir}")
    return 0 if all(r["opened_by"] for r in rows) else 2


def cmd_fetch(a):
    """Fetch one URL on one rung and print the verdict. --save writes the body."""
    p = fetch.fetch(a.url, a.rung, use_proxy=a.proxy, json_match=a.json_match).judge(a.expect)
    if a.run:
        evidence.Evidence(a.run).record(p)
    print(json.dumps(p.summary(), ensure_ascii=False, indent=2))
    if a.save:
        pathlib.Path(a.save).write_text(p.text, encoding="utf-8")
        if p.json:
            pathlib.Path(a.save + ".xhr.json").write_text(json.dumps(p.json, ensure_ascii=False)[:20_000_000], encoding="utf-8")
    return 0 if p.ok else 2


def cmd_inspect(a):
    """Show every structured source on a fetched page and the records the generic finder sees."""
    p = fetch.fetch(a.url, a.rung, use_proxy=a.proxy, json_match=a.json_match).judge()
    print(f"verdict={p.verdict} status={p.status} vendors={p.vendors} bytes={len(p.text)} xhr={len(p.json)}")
    for label, data in extract.all_sources(p):
        recs = extract.find_records(data)
        size = len(json.dumps(data, ensure_ascii=False))
        print(f"  {label}  size={size}  records={len(recs)}")
    ld = extract.jsonld(p.text)
    print(f"  json-ld blocks={len(ld)} types={sorted({str(d.get('@type')) for d in ld if isinstance(d, dict)})[:8]}")
    label, recs = extract.best_records(p)
    print(f"best: {label} with {len(recs)} records")
    for r in recs[: a.show]:
        print("   ", json.dumps(extract.normalize(r, p.final_url), ensure_ascii=False)[:200])
    if a.save:
        pathlib.Path(a.save).write_text(p.text, encoding="utf-8")
        if p.json:
            pathlib.Path(a.save + ".xhr.json").write_text(json.dumps(p.json, ensure_ascii=False), encoding="utf-8")
    return 0 if recs else 2


def cmd_note(a):
    evidence.Evidence(a.run).note(a.kind, a.text, a.cite or [])
    return 0


def cmd_monitor(a):
    from . import monitor
    return monitor.main(a)


def cmd_doctor(a):
    ok = True
    for mod, why in (("requests", "plain and headers rungs"), ("curl_cffi", "tls rung"),
                     ("yaml", "monitor files")):
        try:
            __import__(mod)
            print(f"ok      {mod}  ({why})")
        except ImportError:
            ok = False
            print(f"MISSING {mod}  ({why})  fix: pip install {'pyyaml' if mod == 'yaml' else mod}")
    drv = None
    for mod in ("patchright", "playwright"):
        try:
            __import__(mod)
            drv = drv or mod
            print(f"ok      {mod}  (browser rungs)")
        except ImportError:
            print(f"absent  {mod}")
    if not drv:
        ok = False
        print("MISSING browser driver  fix: pip install patchright && patchright install chrome")
    print(f"home    {HOME}  (runs, browser profile, monitor state)")
    print("proxy   " + ("set via PROXY_URI" if os.environ.get("PROXY_URI") else "none (direct only; set PROXY_URI to enable proxy rungs)"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="webscrape", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("doctor", help="check requirements")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("ladder", help="climb the ladder for one or more URLs and log every attempt")
    s.add_argument("urls", nargs="+")
    s.add_argument("--start", default="plain", choices=fetch.RUNGS)
    s.add_argument("--stop", default="headed", choices=fetch.RUNGS)
    s.add_argument("--expect", help="regex the real content must contain (guards against soft blocks)")
    s.add_argument("--proxy", action="store_true", help="also try tls and browser through $PROXY_URI")
    s.add_argument("--records", action="store_true", help="count records on the page that opened")
    s.add_argument("--json-match", help="only keep browser XHR JSON whose URL contains this")
    s.add_argument("--run", help="run folder for evidence (default ~/.webscrape/runs/<time>)")
    s.set_defaults(fn=cmd_ladder)

    s = sub.add_parser("fetch", help="fetch one URL on one rung")
    s.add_argument("url")
    s.add_argument("--rung", default="tls", choices=fetch.RUNGS)
    s.add_argument("--expect")
    s.add_argument("--proxy", action="store_true")
    s.add_argument("--json-match")
    s.add_argument("--save", help="write the body here (and XHR JSON next to it)")
    s.add_argument("--run", help="also log the attempt to this run folder")
    s.set_defaults(fn=cmd_fetch)

    s = sub.add_parser("inspect", help="list structured sources on a page and the records found")
    s.add_argument("url")
    s.add_argument("--rung", default="tls", choices=fetch.RUNGS)
    s.add_argument("--proxy", action="store_true")
    s.add_argument("--json-match")
    s.add_argument("--show", type=int, default=5)
    s.add_argument("--save")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("note", help="write a journal entry (PLAN, DOING, FOUND, STUCK) citing attempt ids")
    s.add_argument("run")
    s.add_argument("kind")
    s.add_argument("text")
    s.add_argument("--cite", action="append")
    s.set_defaults(fn=cmd_note)

    s = sub.add_parser("monitor", help="run, check or report a monitor (a routine defined in YAML)")
    s.add_argument("action", choices=["run", "verify", "status", "events", "history"])
    s.add_argument("file", help="monitor YAML")
    s.add_argument("--source", help="only this source")
    s.add_argument("--since", help="events since this ISO time")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--id", help="history of one record id")
    s.add_argument("--dry-run", action="store_true", help="fetch and diff but do not write or alert")
    s.set_defaults(fn=cmd_monitor)

    a = ap.parse_args(argv)
    sys.exit(a.fn(a))
