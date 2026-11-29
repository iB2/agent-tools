"""Evidence log. Every request an agent makes is one line, so any claim it reports can be checked.

A run folder holds:
  attempts.jsonl   one object per attempt (id, time, url, rung, client, egress, status, verdict, vendors)
  bodies/<id>.html the body of each attempt, for anyone who wants to read what the site really sent
  bodies/<id>.xhr.json the JSON responses a browser attempt saw, so a parser can be rebuilt offline
  journal.jsonl    the agent's own notes: PLAN, DOING, FOUND, STUCK, each citing attempt ids
"""
import datetime as dt
import hashlib
import json
import pathlib


class Evidence:
    def __init__(self, run_dir, keep_bodies=True):
        self.dir = pathlib.Path(run_dir)
        (self.dir / "bodies").mkdir(parents=True, exist_ok=True)
        self.keep = keep_bodies
        self.n = sum(1 for _ in open(self.dir / "attempts.jsonl", encoding="utf-8")) \
            if (self.dir / "attempts.jsonl").exists() else 0

    def record(self, page):
        self.n += 1
        aid = f"a{self.n:04d}"
        row = {"id": aid, "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        row.update(page.summary())
        if page.text:
            row["sha1"] = hashlib.sha1(page.text.encode("utf-8", "replace")).hexdigest()[:12]
            if self.keep:
                (self.dir / "bodies" / f"{aid}.html").write_text(page.text, encoding="utf-8", errors="replace")
        if self.keep and page.json:
            (self.dir / "bodies" / f"{aid}.xhr.json").write_text(json.dumps(page.json, ensure_ascii=False),
                                                                  encoding="utf-8", errors="replace")
        with open(self.dir / "attempts.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        page.evidence_id = aid
        return aid

    def note(self, kind, text, cites=()):
        kind = kind.upper()
        if kind not in ("PLAN", "DOING", "FOUND", "STUCK"):
            raise ValueError("kind must be PLAN, DOING, FOUND or STUCK")
        row = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "kind": kind,
               "text": text, "cites": list(cites)}
        with open(self.dir / "journal.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load(run_dir):
    p = pathlib.Path(run_dir) / "attempts.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def replay(run_dir, aid):
    """Rebuild the Page of a logged attempt from disk, to write or fix a parser without new requests."""
    from .fetch import Page
    d = pathlib.Path(run_dir)
    row = next(r for r in load(d) if r["id"] == aid)
    body = (d / "bodies" / f"{aid}.html")
    xhr = (d / "bodies" / f"{aid}.xhr.json")
    p = Page(row["url"], row["rung"], row["status"], {}, [], body.read_text(encoding="utf-8") if body.exists() else "",
             row.get("final_url"), json.loads(xhr.read_text(encoding="utf-8")) if xhr.exists() else [])
    p.verdict, p.vendors = row["verdict"], row["vendors"]
    return p
