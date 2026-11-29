"""Example alert channel: append each event to alerts/<date>.jsonl and print one line per event.
Swap this for your own channel (chat bot, e-mail, webhook). The engine only pipes JSON to stdin."""
import datetime as dt
import json
import pathlib
import sys

payload = json.load(sys.stdin)
out = pathlib.Path(__file__).parent / "alerts"
out.mkdir(exist_ok=True)
with open(out / f"{dt.date.today():%Y-%m-%d}.jsonl", "a", encoding="utf-8") as f:
    for e in payload["events"]:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
        print(f"[{payload['monitor']}] {e['kind']:16} {e['source']:14} {str(e.get('name') or e.get('note') or '')[:60]}"
              f" {e.get('old', '')}->{e.get('new', '')} {e.get('pct', '')}")
