from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from config_loader import AppConfig


class QueueReadError(Exception):
    pass


class QueueReader:
    """
    Reads queue files from queue/pending and writes status updates.

    Phase 3 boundary:
    - Reads local queue files only.
    - Does not access Notion.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.pending_dir = self.config.resolve_path("queue.pending_dir")
        self.processing_dir = self.config.resolve_path("queue.processing_dir")
        self.done_dir = self.config.resolve_path("queue.done_dir")
        self.error_dir = self.config.resolve_path("queue.error_dir")

        for directory in [
            self.pending_dir,
            self.processing_dir,
            self.done_dir,
            self.error_dir,
        ]:
            directory.mkdir(parents=True, exist_ok=True)

    def list_pending_files(self) -> list[Path]:
        files = []

        for path in self.pending_dir.glob("*.json"):
            if not path.is_file():
                continue

            if path.name.startswith(".tmp_"):
                continue

            files.append(path)

        return sorted(files, key=lambda item: (item.stat().st_mtime, item.name))

    def read_json_file(self, path: Path) -> dict[str, Any]:
        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except json.JSONDecodeError as exc:
            raise QueueReadError(f"Invalid JSON file: {path}; error={exc}") from exc
        except OSError as exc:
            raise QueueReadError(f"Unable to read queue file: {path}; error={exc}") from exc

        if not isinstance(data, dict):
            raise QueueReadError(f"Queue file must contain a JSON object: {path}")

        return data

    def write_json_file_atomic(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

        temp_path = path.with_name(f".tmp_{path.name}")

        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)

        temp_path.replace(path)

    def get_queue_counts(self) -> dict[str, int]:
        return {
            "pending": self._count_json_files(self.pending_dir),
            "processing": self._count_json_files(self.processing_dir),
            "done": self._count_json_files(self.done_dir),
            "error": self._count_json_files(self.error_dir),
        }

    @staticmethod
    def _count_json_files(directory: Path) -> int:
        return len(
            [
                path
                for path in directory.glob("*.json")
                if path.is_file() and not path.name.startswith(".tmp_")
            ]
        )