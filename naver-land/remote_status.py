"""Read local job totals. No document contents, credentials, or raw data sent."""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from capture_store import summary, export

def report(root, export_csv=False):
    progress = root / "progress.jsonl"
    states = {}
    if progress.exists():
        for line in progress.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                states[row["task"]] = row["status"]
    result = {"tasks": dict(Counter(states.values())), "database_exists": False}
    db_path = root / "articles.sqlite"
    if db_path.is_file():
        with sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro", uri=True) as db:
            result.update(database_exists=True, **summary(db))
            if export_csv:
                tmp = root / "articles.csv.tmp"
                export(db, tmp)
                tmp.replace(root / "articles.csv")
                result["csv_exported_locally"] = True
    elif export_csv:
        raise RuntimeError("NO_LOCAL_DATABASE")
    return result

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=Path.home()/"HITEL-NaverLand")
    p.add_argument("--export",action="store_true")
    args=p.parse_args()
    print("REMOTE_STATUS",json.dumps(report(args.output,args.export),ensure_ascii=False),flush=True)
