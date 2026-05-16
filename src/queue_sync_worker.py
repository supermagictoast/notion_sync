from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any

from config_loader import AppConfig
from queue_locker import QueueClaimError, QueueLocker, QueueMoveError
from queue_reader import QueueReadError, QueueReader
from sync_engine import SyncEngine, SyncEngineError
from validators import QueuePayloadValidator, QueueValidationError


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class QueueSyncWorker:
    """
    Phase 4 queue worker.

    Responsibilities:
    - Continuously scan queue/pending.
    - Move pending files to processing.
    - Read JSON.
    - Validate local queue structure.
    - Call SyncEngine as the only business sync entrypoint.
    - Move successful files to done.
    - Move failed files to error.

    Boundary:
    - Does not import notion_client directly.
    - Does not build Notion payload directly.
    - Does not upload files.
    """

    def __init__(self, config: AppConfig, mode: str) -> None:
        self.config = config
        self.mode = mode
        self.logger = logging.getLogger(__name__)

        self.reader = QueueReader(config)
        self.locker = QueueLocker(config)
        self.validator = QueuePayloadValidator(config)
        self.sync_engine = SyncEngine(config=config, mode=mode)

        self.poll_seconds = float(self.config.get("sync.poll_seconds", 5))
        self.max_files_per_cycle = int(
            self.config.get("sync.max_files_per_cycle", 20)
        )
        self.empty_queue_log_seconds = int(
            self.config.get("sync.empty_queue_log_seconds", 60)
        )

    def run(self, shutdown_event: Event) -> None:
        self.logger.info(
            "Queue sync worker started in phase 4 Notion-sync mode. "
            "poll_seconds=%s mode=%s",
            self.poll_seconds,
            self.mode,
        )

        last_empty_log_at = 0.0

        while not shutdown_event.is_set():
            try:
                pending_files = self.reader.list_pending_files()

                if not pending_files:
                    last_empty_log_at = self._maybe_log_empty_queue(
                        last_empty_log_at
                    )
                    shutdown_event.wait(timeout=self.poll_seconds)
                    continue

                self._process_pending_batch(
                    pending_files=pending_files,
                    shutdown_event=shutdown_event,
                )

            except Exception as exc:
                self.logger.exception(
                    "Queue sync worker cycle failed. Continuing. Error=%s",
                    exc,
                )
                shutdown_event.wait(timeout=self.poll_seconds)

        self.logger.info("Queue sync worker stopped.")

    def _process_pending_batch(
        self,
        pending_files: list[Path],
        shutdown_event: Event,
    ) -> None:
        selected_files = pending_files[: self.max_files_per_cycle]

        self.logger.info(
            "Queue sync worker found %s pending file(s). Processing up to %s.",
            len(pending_files),
            len(selected_files),
        )

        for pending_file in selected_files:
            if shutdown_event.is_set():
                self.logger.info(
                    "Shutdown requested. Stopping before claiming next queue file."
                )
                return

            self._process_one_pending_file(pending_file)

    def _process_one_pending_file(self, pending_file: Path) -> None:
        processing_file: Path | None = None

        try:
            processing_file = self.locker.claim_pending_file(pending_file)
            queue_data = self.reader.read_json_file(processing_file)

            validated = self.validator.validate(queue_data)
            sync_result = self.sync_engine.sync_queue_data(queue_data)

            self._annotate_success(
                queue_data=queue_data,
                validated_record_count=validated.record_count,
                sync_result=sync_result,
            )

            self.reader.write_json_file_atomic(processing_file, queue_data)
            done_file = self.locker.move_to_done(processing_file)

            self.logger.info(
                "Queue file synced or handled and moved to done. file=%s records=%s",
                done_file,
                validated.record_count,
            )

        except QueueClaimError as exc:
            self.logger.warning(
                "Could not claim pending file. Skipping. file=%s error=%s",
                pending_file,
                exc,
            )

        except (QueueReadError, QueueValidationError, SyncEngineError) as exc:
            self.logger.warning(
                "Queue file failed. file=%s error=%s",
                processing_file or pending_file,
                exc,
            )

            if processing_file is not None and processing_file.exists():
                self._mark_processing_file_as_error(
                    processing_file=processing_file,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )

        except Exception as exc:
            self.logger.exception(
                "Unexpected queue processing error. file=%s error=%s",
                processing_file or pending_file,
                exc,
            )

            if processing_file is not None and processing_file.exists():
                self._mark_processing_file_as_error(
                    processing_file=processing_file,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    traceback_text=traceback.format_exc(),
                )

    def _annotate_success(
        self,
        queue_data: dict[str, Any],
        validated_record_count: int,
        sync_result: dict[str, Any],
    ) -> None:
        queue_data.pop("phase3_status", None)

        queue_data["sync_status"] = {
            "status": "handled",
            "handled_at": utc_now_iso(),
            "mode": self.mode,
            "validated_record_count": validated_record_count,
            "sync_result": sync_result,
            "note": (
                "In preview mode, no Notion write is performed. "
                "In confirm mode, this minimal build does not write. "
                "In auto mode, SyncEngine controls Notion writes."
            ),
        }

    def _mark_processing_file_as_error(
        self,
        processing_file: Path,
        error_type: str,
        error_message: str,
        traceback_text: str | None = None,
    ) -> None:
        try:
            queue_data = self.reader.read_json_file(processing_file)
        except Exception:
            queue_data = {
                "unreadable_processing_file": str(processing_file),
            }

        queue_data.pop("phase3_status", None)

        queue_data["sync_status"] = {
            "status": "error",
            "failed_at": utc_now_iso(),
            "mode": self.mode,
            "error_type": error_type,
            "error_message": error_message,
            "traceback": traceback_text,
            "note": (
                "The queue file failed before successful completion. "
                "It was moved to error for inspection or replay."
            ),
        }

        try:
            self.reader.write_json_file_atomic(processing_file, queue_data)
            error_file = self.locker.move_to_error(processing_file)

            self.logger.warning(
                "Queue file moved to error. file=%s error_type=%s",
                error_file,
                error_type,
            )

        except QueueMoveError as exc:
            self.logger.error(
                "Failed to move processing file to error. file=%s error=%s",
                processing_file,
                exc,
            )

    def _maybe_log_empty_queue(self, last_empty_log_at: float) -> float:
        now = datetime.now(timezone.utc).timestamp()

        if now - last_empty_log_at >= self.empty_queue_log_seconds:
            counts = self.reader.get_queue_counts()

            self.logger.info(
                "Queue idle. counts=%s",
                counts,
            )

            return now

        return last_empty_log_at