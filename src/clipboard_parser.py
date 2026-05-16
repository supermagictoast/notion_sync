from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from config_loader import AppConfig


class ClipboardParseError(Exception):
    pass


@dataclass(frozen=True)
class ParsedClipboardPayload:
    sync_marker: str
    sync_target: str
    records: list[dict[str, Any]]
    raw_payload: dict[str, Any]

    @property
    def record_count(self) -> int:
        return len(self.records)

    def first_record_key(self, primary_key: str) -> str:
        if not self.records:
            return "no_record"

        value = self.records[0].get(primary_key)

        if value is None:
            return "missing_key"

        value_text = str(value).strip()
        return value_text if value_text else "empty_key"


class ClipboardParser:
    """
    Parse clipboard text into a structured sync payload.

    Supported format in this phase:
    - JSON only.

    Hard boundary:
    - No Notion access.
    - No queue writing.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.expected_marker = str(
            self.config.get("clipboard.marker", "NOTION_SYNC_RECORD")
        )
        self.expected_target = str(self.config.require("target.name"))

    def parse(self, raw_text: str) -> ParsedClipboardPayload:
        cleaned = self._strip_code_fence(raw_text.strip())

        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ClipboardParseError(
                f"Clipboard content is not valid JSON: {exc}"
            ) from exc

        if not isinstance(payload, dict):
            raise ClipboardParseError("Top-level JSON payload must be an object.")

        sync_marker = payload.get("sync_marker")
        sync_target = payload.get("sync_target")

        if sync_marker != self.expected_marker:
            raise ClipboardParseError(
                f"Invalid sync_marker. Expected {self.expected_marker!r}, "
                f"got {sync_marker!r}."
            )

        if sync_target != self.expected_target:
            raise ClipboardParseError(
                f"Invalid sync_target. Expected {self.expected_target!r}, "
                f"got {sync_target!r}."
            )

        # Supported input shape A:
        # {
        #   "sync_marker": "...",
        #   "sync_target": "...",
        #   "records": [...]
        # }
        records = payload.get("records")

        # Supported input shape B:
        # {
        #   "sync_marker": "...",
        #   "sync_target": "...",
        #   "payload": {
        #       "records": [...]
        #   }
        # }
        if records is None:
            nested_payload = payload.get("payload")
            if isinstance(nested_payload, dict):
                records = nested_payload.get("records")

        if not isinstance(records, list):
            raise ClipboardParseError("Field 'records' must be a list.")

        if not records:
            raise ClipboardParseError("Field 'records' must contain at least one record.")

        for index, record in enumerate(records):
            if not isinstance(record, dict):
                raise ClipboardParseError(
                    f"records[{index}] must be a JSON object."
                )

        # Normalize all accepted input shapes into one internal shape.
        normalized_payload = {
            "sync_marker": str(sync_marker),
            "sync_target": str(sync_target),
            "records": records,
        }

        return ParsedClipboardPayload(
            sync_marker=str(sync_marker),
            sync_target=str(sync_target),
            records=records,
            raw_payload=normalized_payload,
        )

    @staticmethod
    def _strip_code_fence(text: str) -> str:
        """
        Accepts both raw JSON and fenced JSON copied from an AI response:

        ```json
        {...}
        ```

        This keeps the clipboard workflow tolerant without accepting
        arbitrary natural language.
        """
        stripped = text.strip()

        if not stripped.startswith("```"):
            return stripped

        lines = stripped.splitlines()

        if len(lines) >= 3 and lines[0].startswith("```") and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()

        return stripped