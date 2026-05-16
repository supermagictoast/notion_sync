from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from threading import Event

from clipboard_detector import ClipboardDetector
from clipboard_parser import ClipboardParseError, ClipboardParser
from config_loader import AppConfig
from queue_writer import DuplicateClipboardHash, QueueWriter, utc_now_iso

try:
    import pyperclip
except ImportError as exc:  # pragma: no cover
    pyperclip = None  # type: ignore[assignment]
    PYPERCLIP_IMPORT_ERROR = exc
else:
    PYPERCLIP_IMPORT_ERROR = None


class ClipboardWatcher:
    """
    Long-running clipboard watcher.

    Responsibilities:
    - Poll clipboard.
    - Detect valid sync payloads.
    - Parse JSON.
    - Deduplicate by content hash.
    - Write valid payloads to queue/pending.

    Hard boundary:
    - Does not import notion_client.
    - Does not write to Notion.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.detector = ClipboardDetector(config)
        self.parser = ClipboardParser(config)
        self.queue_writer = QueueWriter(config)

        self.poll_seconds = float(self.config.get("clipboard.poll_seconds", 2))
        self.process_initial_content = bool(
            self.config.get("clipboard.process_initial_content", False)
        )
        self.max_text_chars = int(
            self.config.get("clipboard.max_text_chars", 500_000)
        )

        self.clipboard_state_file = self.config.resolve_path(
            "runtime.clipboard_state_file"
        )

        self._last_seen_hash: str | None = None
        self._baseline_initialized = False

    def run(self, shutdown_event: Event) -> None:
        self._ensure_pyperclip_available()

        self.logger.info(
            "Clipboard watcher started. poll_seconds=%s process_initial_content=%s",
            self.poll_seconds,
            self.process_initial_content,
        )

        while not shutdown_event.is_set():
            try:
                self._tick()
            except Exception as exc:
                self.logger.exception(
                    "Clipboard watcher tick failed. Continuing. Error=%s",
                    exc,
                )

            shutdown_event.wait(timeout=self.poll_seconds)

        self.logger.info("Clipboard watcher stopped.")

    def _tick(self) -> None:
        raw_text = self._read_clipboard_text()

        if raw_text is None:
            return

        content_hash = self.queue_writer.compute_hash(raw_text)

        if not self._baseline_initialized:
            self._baseline_initialized = True
            self._last_seen_hash = content_hash
            self._write_clipboard_state(
                content_hash=content_hash,
                status="baseline",
                detail="initial clipboard baseline captured",
            )

            if not self.process_initial_content:
                self.logger.info(
                    "Initial clipboard content was recorded as baseline and skipped."
                )
                return

        if content_hash == self._last_seen_hash:
            return

        self._last_seen_hash = content_hash
        self._write_clipboard_state(
            content_hash=content_hash,
            status="changed",
            detail="clipboard content changed",
        )

        self._handle_changed_clipboard(raw_text=raw_text, content_hash=content_hash)

    def _handle_changed_clipboard(self, raw_text: str, content_hash: str) -> None:
        if len(raw_text) > self.max_text_chars:
            self.logger.warning(
                "Clipboard content ignored because it exceeds max_text_chars=%s.",
                self.max_text_chars,
            )
            return

        detection = self.detector.detect(raw_text)

        if not detection.should_parse:
            self.logger.debug(
                "Clipboard ignored: %s",
                detection.reason,
            )
            return

        if self.queue_writer.has_processed_hash(content_hash):
            self.logger.info(
                "Clipboard content skipped because hash was already processed: %s",
                content_hash[:8],
            )
            return

        try:
            parsed_payload = self.parser.parse(raw_text)
        except ClipboardParseError as exc:
            self.logger.warning(
                "Clipboard candidate rejected during parse: %s",
                exc,
            )
            return

        try:
            queue_file = self.queue_writer.write_pending(
                parsed_payload=parsed_payload,
                content_hash=content_hash,
            )
        except DuplicateClipboardHash:
            self.logger.info(
                "Clipboard content skipped as duplicate after parse: %s",
                content_hash[:8],
            )
            return

        self.logger.info(
            "Clipboard payload accepted and queued. file=%s hash=%s records=%s",
            queue_file,
            content_hash[:8],
            parsed_payload.record_count,
        )

    def _read_clipboard_text(self) -> str | None:
        if pyperclip is None:
            self._ensure_pyperclip_available()
            return None

        try:
            value = pyperclip.paste()
        except Exception as exc:
            self.logger.warning(
                "Failed to read clipboard. Error=%s",
                exc,
            )
            return None

        if value is None:
            return ""

        if not isinstance(value, str):
            return str(value)

        return value

    def _write_clipboard_state(
        self,
        content_hash: str,
        status: str,
        detail: str,
    ) -> None:
        self.clipboard_state_file.parent.mkdir(parents=True, exist_ok=True)

        state = {
            "status": status,
            "detail": detail,
            "content_hash": content_hash,
            "content_hash_short": content_hash[:8],
            "updated_at": utc_now_iso(),
        }

        temp_file = self.clipboard_state_file.with_suffix(".tmp")

        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(state, file, indent=2, ensure_ascii=False)

        temp_file.replace(self.clipboard_state_file)

    def _ensure_pyperclip_available(self) -> None:
        if pyperclip is not None:
            return

        raise RuntimeError(
            "pyperclip is required for clipboard watching. "
            "Install it with: pip install pyperclip"
        ) from PYPERCLIP_IMPORT_ERROR