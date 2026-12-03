"""Append-only client event log, flushed before returning."""
import json
import os
from datetime import datetime
from pathlib import Path

class LiveLog:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def emit(self, event, **data):
        time = datetime.now().astimezone().isoformat(timespec="seconds")
        row = {"time": time, "event": event, "run": os.environ.get("GITHUB_RUN_ID"), **data}
        text = time + " [" + event + "] " + " ".join(f"{k}={v}" for k,v in data.items())
        for name, line in (("live.log", text), ("live_events.jsonl", json.dumps(row, ensure_ascii=False))):
            with (self.root / name).open("a", encoding="utf-8") as f:
                f.write(line.replace("\n", "\\n") + "\n")
                f.flush()
        print(text, flush=True)
