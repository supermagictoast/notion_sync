from __future__ import annotations

import logging
from dataclasses import dataclass

from config_loader import AppConfig


@dataclass(frozen=True)
class DetectionResult:
    should_parse: bool
    reason: str


class ClipboardDetector:
    """
    Fast pre-check for clipboard text.

    This module does not parse business fields deeply.
    It only decides whether a clipboard text is worth sending to the JSON parser.

    Hard boundary:
    - No Notion access.
    - No queue writing.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.marker = str(
            self.config.get("clipboard.marker", "NOTION_SYNC_RECORD")
        )
        self.require_marker = bool(
            self.config.get("clipboard.require_marker", True)
        )
        self.target_name = str(self.config.require("target.name"))

    def detect(self, raw_text: str) -> DetectionResult:
        if not raw_text or not raw_text.strip():
            return DetectionResult(False, "empty clipboard")

        if self.require_marker and self.marker not in raw_text:
            return DetectionResult(False, "missing sync marker")

        if self.target_name not in raw_text:
            return DetectionResult(False, "missing target name")

        return DetectionResult(True, "candidate sync payload")