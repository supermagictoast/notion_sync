from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config_loader import load_config


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def timestamp_for_filename() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Replay a queue file by copying it back to queue/pending. "
            "This script does not access Notion."
        )
    )

    parser.add_argument(
        "queue_file",
        help="Path to a queue file from error, done, processing, or pending.",
    )

    parser.add_argument(
        "--config",
        default="internal_evidence_assets",
        help="Config name or path. Default: internal_evidence_assets",
    )

    parser.add_argument(
        "--move",
        action="store_true",
        help="Move original file instead of copying. Default is copy.",
    )

    parser.add_argument(
        "--keep-status",
        action="store_true",
        help="Keep existing sync_status / phase3_status fields. Default removes them.",
    )

    parser.add_argument(
        "--reason",
        default="manual replay",
        help="Replay reason stored in the new queue file.",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config, PROJECT_ROOT)

    source = Path(args.queue_file)

    if not source.is_absolute():
        source = PROJECT_ROOT / source

    if not source.exists():
        print(f"[ERROR] Source file does not exist: {source}", file=sys.stderr)
        return 1

    pending_dir = config.resolve_path("queue.pending_dir")
    pending_dir.mkdir(parents=True, exist_ok=True)

    try:
        data = read_json(source)
    except Exception as exc:
        print(f"[ERROR] Failed to read source JSON: {exc}", file=sys.stderr)
        return 1

    if not args.keep_status:
        data.pop("sync_status", None)
        data.pop("phase3_status", None)

    data["replay"] = {
        "replayed_at": utc_now_iso(),
        "source_file": str(source),
        "reason": args.reason,
        "mode": "move" if args.move else "copy",
    }

    destination = build_replay_destination(
        pending_dir=pending_dir,
        source=source,
        data=data,
    )

    write_json_atomic(destination, data)

    if args.move:
        source.unlink()

    print("")
    print("Replay queued")
    print("=" * 24)
    print(f"Source:      {source}")
    print(f"Destination: {destination}")
    print(f"Mode:        {'move' if args.move else 'copy'}")
    print("")
    print("The queue sync worker will process the replayed file from queue/pending.")
    print("This script did not access Notion.")

    return 0


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("Queue file must contain a JSON object.")

    return data


def build_replay_destination(
    pending_dir: Path,
    source: Path,
    data: dict[str, Any],
) -> Path:
    payload = data.get("payload")
    records = []

    if isinstance(payload, dict):
        records = payload.get("records") or []

    first_record = records[0] if isinstance(records, list) and records else {}

    if not isinstance(first_record, dict):
        first_record = {}

    evidence_id = str(first_record.get("evidence_id", "unknown")).strip() or "unknown"
    sync_target = str(data.get("sync_target", "unknown")).strip() or "unknown"

    filename = (
        f"{timestamp_for_filename()}__replay__"
        f"{safe_filename(sync_target)}__"
        f"{safe_filename(evidence_id)}__"
        f"{safe_filename(source.stem)[:60]}.json"
    )

    candidate = pending_dir / filename
    counter = 1

    while candidate.exists():
        candidate = pending_dir / (
            f"{timestamp_for_filename()}__replay__"
            f"{safe_filename(sync_target)}__"
            f"{safe_filename(evidence_id)}__dup{counter}.json"
        )
        counter += 1

    return candidate


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temp_path = path.with_name(f".tmp_{path.name}")

    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)

    temp_path.replace(path)


def safe_filename(value: str) -> str:
    allowed = []

    for char in value:
        if char.isalnum() or char in {"_", "-", "."}:
            allowed.append(char)
        else:
            allowed.append("_")

    cleaned = "".join(allowed).strip("._-")

    return cleaned or "empty"


if __name__ == "__main__":
    raise SystemExit(main())