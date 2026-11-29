"""Routine engine. A monitor is a YAML file. Each run fetches every source, turns pages into records,
compares them with the last run and emits events. No model is called during a run.

Run it from any scheduler (cron, Task Scheduler, CI). Exit code 0 = all sources healthy,
1 = some source degraded (fewer records than usual), 2 = some source failed (blocked, challenged, empty).
"""
import datetime as dt
import importlib.util
import json
import os
import pathlib
import random
import shlex
import sqlite3
import statistics
import subprocess
import sys
import time
import urllib.request

from . import evidence, extract, fetch

SCHEMA = """
create table if not exists runs (id integer primary key, started text, finished text, status text);
create table if not exists source_runs (run_id int, source text, rung text, verdict text, records int,
  status text, evidence text, note text);
create table if not exists items (source text, id text, name text, price real, url text, data text,
  first_seen text, last_seen text, present int, primary key (source, id));
create table if not exists history (source text, id text, run_id int, ts text, field text, old text, new text);
create table if not exists events (id integer primary key, ts text, run_id int, source text, item_id text,
  kind text, detail text, alerted int default 0);
create table if not exists source_state (source text primary key, last_good_rung text, last_ok text,
  fails int default 0);
"""


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def load_monitor(path):
    import yaml
    path = pathlib.Path(path).resolve()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["_dir"] = path.parent
    state = pathlib.Path(cfg.get("state", "state"))
    cfg["_state"] = state if state.is_absolute() else path.parent / state
    cfg["_state"].mkdir(parents=True, exist_ok=True)
    return cfg


def db(cfg):
    con = sqlite3.connect(cfg["_state"] / f"{cfg['name']}.sqlite")
    con.executescript(SCHEMA)
    return con


# ---- turning a page into records ------------------------------------------------------

def _pick_source(page, spec):
    """Return the JSON document named by extract.from."""
    frm = spec.get("from", "auto")
    if frm == "next_data":
        nd = extract.next_data(page.text)
        return extract.decode_nested(nd) if nd is not None else None
    if frm.startswith("assign:"):
        return extract.script_assignments(page.text).get(frm.split(":", 1)[1])
    if frm.startswith("window:"):
        return extract.window_state(page.text).get(frm.split(":", 1)[1])
    if frm.startswith("xhr:"):
        needle = frm.split(":", 1)[1]
        hits = [r["data"] for r in page.json if needle in r["url"]]
        if not hits:
            return None
        # several calls of the same query (pagination, refetch): keep the one with most records
        return max(hits, key=lambda d: len(json.dumps(d)))
    if frm == "body":  # the URL itself returns JSON
        try:
            return json.loads(page.text)
        except ValueError:
            return None
    if frm == "jsonld":
        return extract.jsonld(page.text)
    if frm == "script-json":
        return extract.inline_json(page.text)
    return None


def records_from(page, src, cfg):
    """Apply the source's parser or extract spec. Return a list of dicts with id, name, price, url, data."""
    if src.get("parser"):
        ppath = pathlib.Path(src["parser"])
        ppath = ppath if ppath.is_absolute() else cfg["_dir"] / ppath
        spec = importlib.util.spec_from_file_location(f"parser_{src['name']}", ppath)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        out = mod.parse(page)
    else:
        spec = src.get("extract", {}) or {}
        if spec.get("from") == "sitemap":
            return sitemap_records(page)
        if spec.get("from", "auto") == "auto":
            _, raw = extract.best_records(page)
        else:
            doc = _pick_source(page, spec)
            if doc is None:
                return []
            raw = extract.get_path(doc, spec["items"]) if spec.get("items") else extract.find_records(doc)
        fields = spec.get("fields") or {}
        div = float(spec.get("price_divisor", 1) or 1)
        base = spec.get("url_base") or page.final_url
        out = []
        for r in raw:
            if not isinstance(r, dict):
                continue
            n = extract.normalize(r, base)
            for k, pth in fields.items():
                v = None
                for alt in str(pth).split("|"):  # "offer.price|price": first path that exists wins
                    v = extract.first_path(r, alt.strip())
                    if v not in (None, ""):
                        break
                if k == "price":
                    v = extract._num(v)
                n[k] = v
            if n.get("price") is not None and div != 1:
                n["price"] = round(n["price"] / div, 2)
            if isinstance(n.get("url"), str) and not n["url"].startswith("http"):
                from urllib.parse import urljoin
                n["url"] = urljoin(base, n["url"])
            if spec.get("url_template"):
                n["url"] = _template(spec["url_template"], r)
            n["id"] = str(n.get("id") or n.get("url") or n.get("name"))
            n["data"] = {k: extract.first_path(r, k) for k in spec.get("keep", [])}
            out.append(n)
    seen, uniq = set(), []
    for r in out:
        if r.get("id") and r["id"] not in seen:
            seen.add(r["id"])
            uniq.append(r)
    return uniq


def _template(tpl, rec):
    import re as _re
    return _re.sub(r"\{([^}]+)\}", lambda m: str(extract.first_path(rec, m.group(1), "")), tpl)


def sitemap_records(page):
    """<url><loc>..</loc><lastmod>..</lastmod></url> -> records. Catalog-level monitoring (new, removed,
    updated pages) when the pages themselves are walled off but the sitemap is published."""
    import re as _re
    out = []
    for block in _re.findall(r"<url>(.*?)</url>", page.text, _re.S):
        loc = _re.search(r"<loc>\s*(.*?)\s*</loc>", block, _re.S)
        if not loc:
            continue
        lm = _re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, _re.S)
        u = loc.group(1)
        slug = u.rstrip("/").rsplit("/", 1)[-1].replace(".html", "")
        out.append({"id": u, "name": slug.replace("-", " "), "price": None, "url": u,
                    "data": {"lastmod": lm.group(1) if lm else None}})
    return out


# ---- diffing ---------------------------------------------------------------------------

def _pct(old, new):
    try:
        return round((float(new) - float(old)) / float(old) * 100, 2)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def diff_source(con, run_id, source, recs, cfg, baseline, src=None):
    """Compare this run's records with the stored ones and write items, history and events."""
    rules = cfg.get("rules", {}) or {}
    drop_min = float(rules.get("price_drop_pct", 0) or 0)
    rise_min = float(rules.get("price_rise_pct", 0) or 0)
    src = src or {}
    tracked = src.get("track", cfg.get("track", ["price", "name"]))
    ts = now()
    events = []
    cur = con.execute("select id, name, price, url, data, present from items where source=?", (source,))
    stored = {r[0]: {"name": r[1], "price": r[2], "url": r[3], "data": json.loads(r[4] or "{}"), "present": r[5]}
              for r in cur.fetchall()}
    seen = set()
    for r in recs:
        rid = r["id"]
        seen.add(rid)
        old = stored.get(rid)
        row = (r.get("name"), r.get("price"), r.get("url"), json.dumps(r.get("data", {}), ensure_ascii=False))
        if old is None:
            con.execute("insert into items values (?,?,?,?,?,?,?,?,1)", (source, rid, *row, ts, ts))
            if not baseline:
                events.append(("new", rid, {"name": r.get("name"), "price": r.get("price"), "url": r.get("url")}))
            continue
        if not old["present"]:
            events.append(("returned", rid, {"name": r.get("name"), "price": r.get("price"), "url": r.get("url")}))
        for f in tracked:
            ov = old[f] if f in ("name", "price", "url") else old["data"].get(f)
            nv = r.get(f) if f in ("name", "price", "url") else (r.get("data") or {}).get(f)
            if ov == nv or nv is None:
                continue
            if ov is None and f not in ("name", "price", "url"):
                continue  # a field tracked for the first time is not a change; it is stored below
            con.execute("insert into history values (?,?,?,?,?,?,?)", (source, rid, run_id, ts, f, str(ov), str(nv)))
            if f == "price":
                pct = _pct(ov, nv)
                if pct is not None and pct < 0 and -pct >= drop_min:
                    events.append(("price_drop", rid, {"name": r.get("name"), "old": ov, "new": nv, "pct": pct, "url": r.get("url")}))
                elif pct is not None and pct > 0 and pct >= rise_min:
                    events.append(("price_rise", rid, {"name": r.get("name"), "old": ov, "new": nv, "pct": pct, "url": r.get("url")}))
            else:
                events.append(("changed", rid, {"field": f, "old": ov, "new": nv}))
        con.execute("update items set name=?, price=?, url=?, data=?, last_seen=?, present=1 where source=? and id=?",
                    (*row, ts, source, rid))
    # removals only make sense when this run saw a full listing. A partial page would fake them.
    if src.get("track_removed", cfg.get("track_removed", True)) and not baseline:
        prev_present = [k for k, v in stored.items() if v["present"]]
        if prev_present and len(recs) >= 0.8 * len(prev_present):
            for rid in prev_present:
                if rid not in seen:
                    con.execute("update items set present=0 where source=? and id=?", (source, rid))
                    events.append(("removed", rid, {"name": stored[rid]["name"], "price": stored[rid]["price"]}))
    for kind, rid, detail in events:
        con.execute("insert into events (ts, run_id, source, item_id, kind, detail) values (?,?,?,?,?,?)",
                    (ts, run_id, source, rid, kind, json.dumps(detail, ensure_ascii=False)))
    return events


# ---- alerts and heartbeat ---------------------------------------------------------------

def deliver(cfg, payload):
    """Send events to the user's own channel. The engine knows nothing about the channel itself."""
    al = cfg.get("alerts", {}) or {}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ok = True
    if al.get("command"):
        cmd = al["command"]
        try:
            r = subprocess.run(cmd if os.name == "nt" else shlex.split(cmd), input=data, cwd=cfg["_dir"],
                               capture_output=True, timeout=120, shell=(os.name == "nt"))
            ok = ok and r.returncode == 0
        except Exception as e:  # noqa: BLE001
            print(f"alert command failed: {e}", file=sys.stderr)
            ok = False
    if al.get("webhook"):
        try:
            req = urllib.request.Request(al["webhook"], data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
        except Exception as e:  # noqa: BLE001
            print(f"alert webhook failed: {e}", file=sys.stderr)
            ok = False
    return ok


# ---- one run -----------------------------------------------------------------------------

def run(cfg, only=None, dry=False):
    con = db(cfg)
    started = now()
    run_id = con.execute("insert into runs (started, status) values (?, 'running')", (started,)).lastrowid
    run_dir = cfg["_state"] / "runs" / f"{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{run_id}"
    ev = evidence.Evidence(run_dir, keep_bodies=cfg.get("keep_bodies", True))
    pace = cfg.get("pace", [2, 5])
    health = {"monitor": cfg["name"], "run_id": run_id, "started": started, "sources": {}}
    all_events = []
    sources = [s for s in cfg["sources"] if not only or s["name"] == only]
    for i, src in enumerate(sources):
        name = src["name"]
        st = con.execute("select last_good_rung, fails from source_state where source=?", (name,)).fetchone()
        start = (st[0] if st and st[0] else src.get("rung", "plain"))
        recs, note, attempts, page = [], "", [], None
        for j, url in enumerate(src.get("urls") or [src["url"]]):
            pg, att = fetch.climb(url, start=start, stop=src.get("max_rung", "headed"),
                                  expect=src.get("expect"), use_proxy=src.get("proxy", False),
                                  evidence=ev, json_match=src.get("json_match"))
            attempts += att
            if not pg:
                page = None
                break
            page = pg
            try:
                recs += records_from(pg, src, cfg)
            except Exception as e:  # noqa: BLE001
                note = f"parser error: {type(e).__name__}: {e}"
            if j < len(src.get("urls") or [1]) - 1:
                time.sleep(random.uniform(*pace))
        prev = [r[0] for r in con.execute(
            "select records from source_runs where source=? and status in ('ok','degraded') order by rowid desc limit 5",
            (name,)).fetchall()]
        minimum = int(src.get("min_records", 1))
        if not page:
            status = "failed"
            last = attempts[-1] if attempts else None
            note = note or f"no rung opened it; last {last.rung if last else '-'}: {last.verdict if last else '-'}"
        elif len(recs) < minimum:
            status = "failed"
            note = note or f"{len(recs)} records, expected at least {minimum} (layout change or soft block)"
        elif prev and len(recs) < 0.5 * statistics.median(prev):
            status = "degraded"
            note = f"{len(recs)} records vs usual {statistics.median(prev):.0f}"
        else:
            status = "ok"
        baseline = not prev
        events = []
        if not dry and status in ("ok", "degraded"):
            events = diff_source(con, run_id, name, recs, cfg, baseline, src)
            con.execute("insert into source_state (source, last_good_rung, last_ok, fails) values (?,?,?,0) "
                        "on conflict(source) do update set last_good_rung=excluded.last_good_rung, "
                        "last_ok=excluded.last_ok, fails=0", (name, page.rung, now()))
            if baseline:
                events = [("baseline", None, {"records": len(recs), "rung": page.rung})]
                con.execute("insert into events (ts, run_id, source, item_id, kind, detail) values (?,?,?,?,?,?)",
                            (now(), run_id, name, None, "baseline", json.dumps(events[0][2])))
            was_failing = st and st[1]
            if was_failing:
                events.append(("source_recovered", None, {"after_fails": st[1], "rung": page.rung}))
        elif not dry:
            fails = (st[1] if st else 0) + 1
            con.execute("insert into source_state (source, last_good_rung, fails) values (?,?,?) "
                        "on conflict(source) do update set fails=?", (name, None, fails, fails))
            events = [("source_failed", None, {"note": note, "fails_in_a_row": fails,
                                               "trail": [f"{p.rung}:{p.status}:{p.verdict}" for p in attempts]})]
            con.execute("insert into events (ts, run_id, source, item_id, kind, detail) values (?,?,?,?,?,?)",
                        (now(), run_id, name, None, "source_failed", json.dumps(events[0][2], ensure_ascii=False)))
        if not dry:
            con.execute("insert into source_runs values (?,?,?,?,?,?,?,?)",
                        (run_id, name, page.rung if page else None,
                         page.verdict if page else (attempts[-1].verdict if attempts else "error"),
                         len(recs), status, ",".join(getattr(p, "evidence_id", "") for p in attempts), note))
            con.commit()
        health["sources"][name] = {"status": status, "rung": page.rung if page else None, "records": len(recs),
                                   "note": note, "events": len(events)}
        all_events += [{"source": name, "kind": k, "item": rid, **d} for k, rid, d in events]
        print(f"{status:9} {name:28} rung={page.rung if page else '-':8} records={len(recs):4} events={len(events):3} {note}",
              flush=True)
        if i < len(sources) - 1:
            time.sleep(random.uniform(*pace))
    worst = max((s["status"] for s in health["sources"].values()),
                key=lambda s: {"ok": 0, "degraded": 1, "failed": 2}[s], default="ok")
    health.update(finished=now(), status=worst, evidence=str(run_dir))
    if not dry:
        con.execute("update runs set finished=?, status=? where id=?", (health["finished"], worst, run_id))
        con.commit()
        (cfg["_state"] / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
        alert_on = set((cfg.get("alerts", {}) or {}).get("on", ["new", "price_drop", "removed", "returned",
                                                                 "source_failed", "source_recovered"]))
        to_send = [e for e in all_events if e["kind"] in alert_on]
        if to_send:
            if deliver(cfg, {"monitor": cfg["name"], "run_id": run_id, "events": to_send, "health": health}):
                con.execute("update events set alerted=1 where run_id=? and kind in (%s)" %
                            ",".join("?" * len(alert_on)), (run_id, *alert_on))
                con.commit()
        hb = (cfg.get("heartbeat", {}) or {}).get("command")
        if hb:
            subprocess.run(hb, shell=True, cwd=cfg["_dir"], input=json.dumps(health).encode(), timeout=60)
    return {"ok": 0, "degraded": 1, "failed": 2}[worst]


# ---- verification against what a person sees ---------------------------------------------

def _screen_text(html):
    import re as _re
    t = _re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</>", " ", html or "")
    t = _re.sub(r"<[^>]+>", " ", t).replace("&nbsp;", " ")
    return _re.sub(r"\s+", " ", t)


def _price_on_screen(price, text):
    """True when the price appears as a person would read it, in 1.234,56 or 1,234.56 style,
    tolerating integer and cents split into separate elements and hidden zero cents."""
    import re as _re
    whole, cents = f"{price:.2f}".split(".")
    groups = f"{int(whole):,}"
    for sep_th, sep_dec in ((".", ","), (",", ".")):
        ip = _re.escape(groups.replace(",", sep_th))
        if cents == "00":
            pat = ip + r"(?!\s*[.,]\s*\d)|" + ip + r"\s*" + _re.escape(sep_dec) + r"\s*00"
        else:
            pat = ip + r"\s*" + _re.escape(sep_dec) + r"?\s*" + cents + r"(?!\d)"
        if _re.search(r"(?<![\d.,])(?:" + pat + ")", text):
            return True
    return False


def verify(cfg, only=None, rung=None, sample=0):
    """Render each source like a person would and check that extracted prices are the ones on screen.
    Only records whose name is rendered are judged (lazy grids hide the rest). Prints a verdict per source."""
    ev = evidence.Evidence(cfg["_state"] / "verify")
    con = db(cfg)
    worst = 0
    for src in cfg["sources"]:
        if only and src["name"] != only:
            continue
        frm = (src.get("extract") or {}).get("from")
        if frm == "sitemap":
            print(f"n/a   {src['name']:14} catalog source (sitemap): no prices to check on a screen")
            continue
        st = con.execute("select last_good_rung from source_state where source=?", (src["name"],)).fetchone()
        last = st[0] if st else None
        url = (src.get("urls") or [src["url"]])[0]
        if src.get("verify_url"):
            # the source is machine-readable (JSON). Take records from it as a run would, then judge
            # them against the human page that shows the same items.
            data_page, _ = fetch.climb(url, start=last or src.get("rung", "plain"), stop=src.get("max_rung", "headed"),
                                       evidence=ev, json_match=src.get("json_match"))
            if not data_page:
                print(f"SKIP  {src['name']:14} data source did not open")
                worst = max(worst, 1)
                continue
            recs = records_from(data_page, src, cfg)
            r = rung or "headed"
            page = fetch.fetch(src["verify_url"], r).judge()
        else:
            r = rung or ("headed" if last == "headed" or src.get("rung") == "headed" else "browser")
            page = fetch.fetch(url, r, json_match=src.get("json_match")).judge()
            recs = records_from(page, src, cfg) if page.ok else []
        ev.record(page)
        if not page.ok:
            print(f"SKIP  {src['name']:14} page not opened on {r}: {page.verdict}")
            worst = max(worst, 1)
            continue
        # unavailable items often show "out of stock" instead of a price: not judged
        priced = [x for x in recs if x.get("price") is not None
                  and (x.get("data") or {}).get("available") is not False]
        if not priced:
            print(f"n/a   {src['name']:14} {len(recs)} records without prices to check")
            continue
        text = _screen_text(page.text)
        shown = [x for x in priced if x.get("name") and str(x["name"])[:30] in text]
        if sample:
            shown = shown[:sample]
        good = [x for x in shown if _price_on_screen(float(x["price"]), text)]
        ratio = len(good) / len(shown) if shown else 0
        verdict = "PASS" if shown and ratio >= 0.9 else ("WEAK" if shown else "NONE")
        worst = max(worst, 0 if verdict == "PASS" else 2)
        print(f"{verdict:5} {src['name']:14} {len(good)}/{len(shown)} rendered prices match "
              f"({len(priced)} extracted, rung {r}, evidence {getattr(page, 'evidence_id', '-')})")
        for x in [x for x in shown if x not in good][:3]:
            i = text.find(str(x["name"])[:30])
            print(f"        extracted {x['price']} but screen shows: {text[i:i + 160]!r}")
    return worst


def main(a):
    cfg = load_monitor(a.file)
    if a.action == "run":
        return run(cfg, a.source, a.dry_run)
    if a.action == "verify":
        return verify(cfg, a.source)
    con = db(cfg)
    if a.action == "status":
        hp = cfg["_state"] / "health.json"
        print(hp.read_text(encoding="utf-8") if hp.exists() else "no run yet")
        for row in con.execute("select source, last_good_rung, last_ok, fails from source_state order by source"):
            print(f"  {row[0]:28} last_good_rung={row[1]} last_ok={row[2]} fails_in_a_row={row[3]}")
        return 0
    if a.action == "events":
        q, args = "select ts, source, kind, item_id, detail from events", []
        if a.since:
            q, args = q + " where ts >= ?", [a.since]
        for row in con.execute(q + " order by id desc limit ?", (*args, a.limit)):
            print(json.dumps({"ts": row[0], "source": row[1], "kind": row[2], "item": row[3], **json.loads(row[4])},
                             ensure_ascii=False))
        return 0
    if a.action == "history":
        for row in con.execute("select ts, source, field, old, new from history where id=? order by ts", (a.id,)):
            print(*row, sep="  ")
        return 0
    return 1
