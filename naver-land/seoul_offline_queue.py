#!/usr/bin/env python3
"""Offline Seoul region capture queue and JSON evidence audit; no network or DB."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

GROUPS = [("complexes", "아파트·오피스텔"), ("houses", "빌라·주택"),
          ("rooms", "원룸·투룸"), ("offices", "상가·업무·공장·토지")]

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)

def prepare(manifest):
    if manifest.get("complete") is not True:
        raise ValueError("REGION_MANIFEST_INCOMPLETE")
    districts = manifest["districts"]
    if len(districts) != 25:
        raise ValueError("DISTRICT_COUNT_INVALID")
    codes = set()
    tasks = []
    for district in districts:
        dc = district["district_code"]
        for dong in district["dongs"]:
            code = dong["code"]
            if not re.fullmatch(r"11[0-9]{8}", code) or code[:5] != dc[:5] or code in codes:
                raise ValueError("REGION_CODE_INVALID_OR_DUPLICATE:" + code)
            codes.add(code)
            for category, label in GROUPS:
                tasks.append({
                    "task_id": code + ":" + category,
                    "district": district["district"], "district_code": dc,
                    "dong": dong["name"], "cortarNo": code,
                    "category": category, "category_label": label,
                    "trade_selection": "all", "status": "awaiting_authorized_source",
                    "raw_dir": f"raw/{dc}/{code}/{category}",
                    "completion_requires": "verified_complex_inventory_and_lists" if category == "complexes" else "continuous_list_pages_and_terminal_flag"
                })
    if len(codes) != 467 or len(tasks) != 1868:
        raise ValueError("SEOUL_INVENTORY_COUNT_INVALID")
    return {"district_count": len(districts), "dong_count": len(codes), "task_count": len(tasks),
            "network_requests": 0, "tasks": tasks}

def page_no(path):
    m = re.search(r"page[-_](\d+)\.json$", path.name)
    return int(m.group(1)) if m else -1

def audit(directory):
    files = sorted(Path(directory).glob("*page*.json"), key=page_no)
    seen, issues, pages = set(), [], []
    if not files:
        return {"status": "missing", "pages": 0, "unique_articles": 0, "issues": ["NO_PAGE_FILES"]}
    for index, path in enumerate(files, 1):
        no = page_no(path)
        try:
            obj = read_json(path)
            rows = obj["articleList"]
            more = obj["isMoreData"]
            if not isinstance(rows, list) or not isinstance(more, bool):
                raise ValueError("INVALID_BODY")
            ids = [str(x.get("articleNo", "")) for x in rows if isinstance(x, dict)]
            if len(ids) != len(rows) or any(not re.fullmatch(r"\d+", x) for x in ids):
                raise ValueError("INVALID_ARTICLE_ID")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            issues.append(f"INVALID_PAGE:{path.name}:{type(exc).__name__}")
            continue
        if no != index:
            issues.append(f"PAGE_SEQUENCE_GAP_OR_DUPLICATE:{no}:expected{index}")
        duplicates = len(ids) - len(set(ids)) + len(set(ids) & seen)
        if duplicates:
            issues.append(f"DUPLICATE_ARTICLE_IDS:{no}:{duplicates}")
        if more and not rows:
            issues.append(f"EMPTY_NONTERMINAL_PAGE:{no}")
        if not more and index != len(files):
            issues.append(f"DATA_AFTER_TERMINAL_PAGE:{no}")
        seen.update(ids)
        pages.append({"file": path.name, "page": no, "rows": len(rows), "isMoreData": more,
                      "duplicates": duplicates, "mapExposedCount": obj.get("mapExposedCount"),
                      "nonMapExposedIncluded": obj.get("nonMapExposedIncluded")})
    terminal = bool(pages) and pages[-1]["isMoreData"] is False
    if not terminal:
        issues.append("TERMINAL_PAGE_NOT_OBSERVED")
    return {"status": "complete" if terminal and not issues else "incomplete",
            "pages": len(pages), "unique_articles": len(seen),
            "total_rows": sum(p["rows"] for p in pages), "terminal": terminal,
            "issues": issues, "page_evidence": pages}

def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        write_json(p/"page-1.json",{"articleList":[{"articleNo":"1"},{"articleNo":"2"}],"isMoreData":True})
        write_json(p/"page-2.json",{"articleList":[{"articleNo":"3"}],"isMoreData":False})
        assert audit(p)["status"] == "complete"
        write_json(p/"page-2.json",{"articleList":[{"articleNo":"2"}],"isMoreData":False})
        assert audit(p)["status"] == "incomplete"
        write_json(p/"page-2.json",{"articleList":[{"articleNo":"3"}],"isMoreData":True})
        assert "TERMINAL_PAGE_NOT_OBSERVED" in audit(p)["issues"]
    print("OFFLINE_TESTS_PASS")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    q = sub.add_parser("prepare")
    q.add_argument("--manifest", required=True)
    q.add_argument("--output", required=True)
    a = sub.add_parser("audit")
    a.add_argument("--directory", required=True)
    a.add_argument("--output")
    sub.add_parser("selftest")
    args = parser.parse_args()
    if args.mode == "prepare":
        result = prepare(read_json(args.manifest))
        write_json(args.output, result)
        print(json.dumps({k:v for k,v in result.items() if k!="tasks"},ensure_ascii=False))
    elif args.mode == "audit":
        result = audit(args.directory)
        if args.output:
            write_json(args.output, result)
        print(json.dumps(result, ensure_ascii=False))
    else:
        selftest()

if __name__ == "__main__":
    main()
