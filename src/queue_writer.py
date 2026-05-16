from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clipboard_parser import ParsedClipboardPayload
from config_loader import AppConfig


class DuplicateClipboardHash(Exception):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def local_timestamp_for_filename() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


class QueueWriter:
    """
    Writes parsed clipboard payloads to queue/pending.

    Hard boundary:
    - No Notion access.
    - No business sync.
    - No field adapter logic.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.pending_dir = self.config.resolve_path("queue.pending_dir")
        self.hashes_file = self.config.resolve_path(
            "runtime.processed_clipboard_hashes_file"
        )
        self.atomic_write = bool(self.config.get("queue.atomic_write", True))

        self.primary_key = str(self.config.require("target.primary_key"))

        self.pending_dir.mkdir(parents=True, exist_ok=True)
        self.hashes_file.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def compute_hash(raw_text: str) -> str:
        return hashlib.sha256(raw_text.encode("utf-8")).hexdigest()

    def has_processed_hash(self, content_hash: str) -> bool:
        store = self._load_hash_store()
        items = store.get("items", {})
        return isinstance(items, dict) and content_hash in items

    def write_pending(
        self,
        parsed_payload: ParsedClipboardPayload,
        content_hash: str,
    ) -> Path:
        if self.has_processed_hash(content_hash):
            raise DuplicateClipboardHash(content_hash)

        queue_file = self._build_queue_file_path(
            parsed_payload=parsed_payload,
            content_hash=content_hash,
        )

        queue_payload = {
            "queue_schema_version": 1,
            "source": "clipboard",
            "queued_at": utc_now_iso(),
            "content_hash": content_hash,
            "sync_marker": parsed_payload.sync_marker,
            "sync_target": parsed_payload.sync_target,
            "record_count": parsed_payload.record_count,
            "payload": parsed_payload.raw_payload,
        }

        self._atomic_json_write(queue_file, queue_payload)
        self._mark_hash_processed(
            content_hash=content_hash,
            queue_file=queue_file,
            parsed_payload=parsed_payload,
        )

        self.logger.info(
            "Queued clipboard payload: %s",
            queue_file,
        )

        return queue_file

    def _build_queue_file_path(
        self,
        parsed_payload: ParsedClipboardPayload,
        content_hash: str,
    ) -> Path:
        timestamp = local_timestamp_for_filename()
        target = sanitize_filename_part(parsed_payload.sync_target)
        record_key = sanitize_filename_part(
            parsed_payload.first_record_key(self.primary_key)
        )
        hash8 = content_hash[:8]

        filename = f"{timestamp}__{target}__{record_key}__{hash8}.json"
        return self.pending_dir / filename

    def _mark_hash_processed(
        self,
        content_hash: str,
        queue_file: Path,
        parsed_payload: ParsedClipboardPayload,
    ) -> None:
        store = self._load_hash_store()

        if "items" not in store or not isinstance(store["items"], dict):
            store["items"] = {}

        store["items"][content_hash] = {
            "processed_at": utc_now_iso(),
            "queue_file": str(queue_file),
            "sync_target": parsed_payload.sync_target,
            "record_count": parsed_payload.record_count,
        }

        self._atomic_json_write(self.hashes_file, store)

    def _load_hash_store(self) -> dict[str, Any]:
        if not self.hashes_file.exists():
            return {
                "version": 1,
                "items": {},
            }

        try:
            with self.hashes_file.open("r", encoding="utf-8") as file:
                data = json.load(file)

            if isinstance(data, dict):
                if "items" not in data:
                    data["items"] = {}
                return data

            return {
                "version": 1,
                "items": {},
            }

        except Exception as exc:
            self.logger.warning(
                "Failed to read hash store. Starting with empty store. File=%s Error=%s",
                self.hashes_file,
                exc,
            )
            return {
                "version": 1,
                "items": {},
            }

    def _atomic_json_write(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

        if self.atomic_write:
            temp_path = path.with_name(f".tmp_{path.name}")
        else:
            temp_path = path

        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)

        if self.atomic_write:
            temp_path.replace(path)


def sanitize_filename_part(value: str) -> str:
    cleaned = value.strip()
    cleaned = re.sub(r"[^\w.\-]+", "_", cleaned, flags=re.UNICODE)
    cleaned = cleaned.strip("._-")

    if not cleaned:
        return "empty"

    return cleaned[:80]