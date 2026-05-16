from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config_loader import load_config


SECTIONS = ("pending", "processing", "done", "error")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect local queue directories."
    )

    parser.add_argument(
        "--config",
        default="internal_evidence_assets",
        help="Config name or path. Default: internal_evidence_assets",
    )

    parser.add_argument(
        "--section",
        choices=("all", *SECTIONS),
        default="all",
        help="Queue section to inspect.",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum files to show per section.",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON output.",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config, PROJECT_ROOT)

    selected_sections = SECTIONS if args.section == "all" else (args.section,)

    report = {
        "project_root": str(PROJECT_ROOT),
        "config_path": str(config.path),
        "sections": {},
    }

    for section in selected_sections:
        directory = config.resolve_path(f"queue.{section}_dir")
        files = list_queue_files(directory)

        report["sections"][section] = {
            "directory": str(directory),
            "count": len(files),
            "files": [
                summarize_queue_file(path)
                for path in files[: args.limit]
            ],
        }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_text_report(report)

    return 0


def list_queue_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []

    files = [
        path
        for path in directory.glob("*.json")
        if path.is_file() and not path.name.startswith(".tmp_")
    ]

    return sorted(
        files,
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )


def summarize_queue_file(path: Path) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "file": str(path),
        "name": path.name,
        "modified_at_epoch": path.stat().st_mtime,
        "readable": True,
    }

    try:
        data = read_json(path)
    except Exception as exc:
        summary["readable"] = False
        summary["error"] = str(exc)
        return summary

    payload = data.get("payload")
    records = []

    if isinstance(payload, dict):
        records = payload.get("records") or []

    first_record = records[0] if isinstance(records, list) and records else {}

    if not isinstance(first_record, dict):
        first_record = {}

    status = data.get("sync_status") or data.get("phase3_status") or {}

    if not isinstance(status, dict):
        status = {}

    summary.update(
        {
            "source": data.get("source"),
            "queued_at": data.get("queued_at"),
            "sync_target": data.get("sync_target"),
            "record_count": data.get("record_count"),
            "content_hash": data.get("content_hash"),
            "content_hash_short": str(data.get("content_hash", ""))[:8],
            "first_evidence_id": first_record.get("evidence_id"),
            "status": status.get("status"),
            "mode": status.get("mode"),
            "error_type": status.get("error_type"),
            "error_message": status.get("error_message"),
        }
    )

    return summary


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("JSON root is not an object.")

    return data


def print_text_report(report: dict[str, Any]) -> None:
    print("")
    print("notion_sync queue inspection")
    print("=" * 36)
    print(f"Project root: {report['project_root']}")
    print(f"Config:       {report['config_path']}")
    print("")

    for section, info in report["sections"].items():
        print(f"[{section}] count={info['count']}")
        print(f"Directory: {info['directory']}")

        if not info["files"]:
            print("  No files.")
            print("")
            continue

        for item in info["files"]:
            print(f"  - {item['name']}")

            if not item.get("readable", True):
                print(f"    unreadable: {item.get('error')}")
                continue

            print(f"    queued_at:      {item.get('queued_at')}")
            print(f"    sync_target:    {item.get('sync_target')}")
            print(f"    record_count:   {item.get('record_count')}")
            print(f"    evidence_id:    {item.get('first_evidence_id')}")
            print(f"    hash:           {item.get('content_hash_short')}")
            print(f"    status:         {item.get('status')}")
            print(f"    mode:           {item.get('mode')}")

            if item.get("error_type") or item.get("error_message"):
                print(f"    error_type:     {item.get('error_type')}")
                print(f"    error_message:  {item.get('error_message')}")

        print("")


if __name__ == "__main__":
    raise SystemExit(main())