from __future__ import annotations

import logging
from pathlib import Path

from config_loader import AppConfig


class QueueClaimError(Exception):
    pass


class QueueMoveError(Exception):
    pass


class QueueLocker:
    """
    Moves files between queue states.

    The move from pending to processing is the local lock.
    Once a file is in processing, no other worker should process the same file.

    Phase 3 boundary:
    - Local filesystem state only.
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

    def claim_pending_file(self, pending_file: Path) -> Path:
        if not pending_file.exists():
            raise QueueClaimError(f"Pending file no longer exists: {pending_file}")

        destination = self._unique_destination(
            directory=self.processing_dir,
            filename=pending_file.name,
        )

        try:
            pending_file.replace(destination)
        except OSError as exc:
            raise QueueClaimError(
                f"Unable to move pending file to processing: "
                f"{pending_file} -> {destination}; error={exc}"
            ) from exc

        self.logger.info(
            "Claimed queue file: %s -> %s",
            pending_file,
            destination,
        )

        return destination

    def move_to_done(self, processing_file: Path) -> Path:
        return self._move_from_processing(
            processing_file=processing_file,
            target_dir=self.done_dir,
            state_name="done",
        )

    def move_to_error(self, processing_file: Path) -> Path:
        return self._move_from_processing(
            processing_file=processing_file,
            target_dir=self.error_dir,
            state_name="error",
        )

    def move_processing_back_to_pending(self, processing_file: Path) -> Path:
        return self._move_from_processing(
            processing_file=processing_file,
            target_dir=self.pending_dir,
            state_name="pending",
        )

    def _move_from_processing(
        self,
        processing_file: Path,
        target_dir: Path,
        state_name: str,
    ) -> Path:
        if not processing_file.exists():
            raise QueueMoveError(f"Processing file no longer exists: {processing_file}")

        destination = self._unique_destination(
            directory=target_dir,
            filename=processing_file.name,
        )

        try:
            processing_file.replace(destination)
        except OSError as exc:
            raise QueueMoveError(
                f"Unable to move processing file to {state_name}: "
                f"{processing_file} -> {destination}; error={exc}"
            ) from exc

        self.logger.info(
            "Moved queue file to %s: %s -> %s",
            state_name,
            processing_file,
            destination,
        )

        return destination

    @staticmethod
    def _unique_destination(directory: Path, filename: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)

        candidate = directory / filename

        if not candidate.exists():
            return candidate

        stem = candidate.stem
        suffix = candidate.suffix

        counter = 1

        while True:
            next_candidate = directory / f"{stem}__dup{counter}{suffix}"

            if not next_candidate.exists():
                return next_candidate

            counter += 1