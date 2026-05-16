from __future__ import annotations

import ctypes
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config_loader import AppConfig
from shutdown_handler import ShutdownController

import threading
from clipboard_watcher import ClipboardWatcher
from queue_sync_worker import QueueSyncWorker


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SessionLock:
    lock_path: Path
    session_id: str
    logger: logging.Logger

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)

        if self.lock_path.exists():
            lock_data = self._read_existing_lock()
            existing_pid = lock_data.get("pid")

            if isinstance(existing_pid, int) and process_exists(existing_pid):
                raise RuntimeError(
                    "Another session appears to be running. "
                    f"Lock file: {self.lock_path}; pid: {existing_pid}"
                )

            self.logger.warning(
                "Found stale session lock. Removing: %s",
                self.lock_path,
            )
            self.lock_path.unlink(missing_ok=True)

        lock_payload = {
            "session_id": self.session_id,
            "pid": os.getpid(),
            "created_at": utc_now_iso(),
            "lock_file": str(self.lock_path),
        }

        try:
            with self.lock_path.open("x", encoding="utf-8") as file:
                json.dump(lock_payload, file, indent=2, ensure_ascii=False)
        except FileExistsError as exc:
            raise RuntimeError(
                f"Unable to acquire session lock: {self.lock_path}"
            ) from exc

        self.logger.info("Acquired session lock: %s", self.lock_path)

    def release(self) -> None:
        if not self.lock_path.exists():
            return

        try:
            lock_data = self._read_existing_lock()
            if lock_data.get("session_id") != self.session_id:
                self.logger.warning(
                    "Session lock belongs to another session. Not removing: %s",
                    self.lock_path,
                )
                return

            self.lock_path.unlink(missing_ok=True)
            self.logger.info("Released session lock: %s", self.lock_path)

        except Exception as exc:
            self.logger.error("Failed to release session lock: %s", exc)

    def _read_existing_lock(self) -> dict[str, Any]:
        try:
            with self.lock_path.open("r", encoding="utf-8") as file:
                data = json.load(file)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def process_exists(pid: int) -> bool:
    if pid <= 0:
        return False

    if os.name == "nt":
        return windows_process_exists(pid)

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def windows_process_exists(pid: int) -> bool:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        int(pid),
    )

    if handle:
        kernel32.CloseHandle(handle)
        return True

    return False


class SessionManager:
    def __init__(
        self,
        config: AppConfig,
        mode: str,
        project_root: Path,
    ) -> None:
        self.config = config
        self.mode = mode
        self.project_root = project_root
        self.session_id = str(uuid.uuid4())
        self.logger = logging.getLogger(__name__)
        self.shutdown = ShutdownController()
        self.worker_threads: list[threading.Thread] = []

        self.state_file = self.config.resolve_path("session.state_file")
        self.lock_file = self.config.resolve_path("session.lock_file")
        self.heartbeat_seconds = int(
            self.config.get("session.heartbeat_seconds", 60)
        )
        self.use_session_lock = bool(
            self.config.get("session.use_session_lock", True)
        )

    def run(self) -> None:
        self.logger.info("Starting long-running session.")
        self.logger.info("Session id: %s", self.session_id)
        self.logger.info("Mode: %s", self.mode)
        self.logger.info("Press Ctrl+C to stop the session.")

        session_lock = SessionLock(
            lock_path=self.lock_file,
            session_id=self.session_id,
            logger=self.logger,
        )

        try:
            if self.use_session_lock:
                session_lock.acquire()

            self.shutdown.register_signal_handlers()

            self._write_state("STARTING")
            self._start_phase_4_workers()
            self._write_state("RUNNING")

            self._run_idle_loop()

            self._write_state("SHUTTING_DOWN")
            self.logger.info("Session is shutting down gracefully.")

        except Exception:
            self._write_state("FAILED")
            self.logger.exception("Session failed.")
            raise

        finally:
            self._join_worker_threads()
            self._write_state("STOPPED")
            if self.use_session_lock:
                session_lock.release()
            self.logger.info("Session stopped.")

    def _start_phase_4_workers(self) -> None:
        clipboard_enabled = bool(self.config.get("clipboard.enabled", True))
        queue_sync_enabled = bool(self.config.get("sync.enabled", True))

        if clipboard_enabled:
            watcher = ClipboardWatcher(self.config)
            self._start_worker_thread(
                name="clipboard_watcher",
                target=watcher.run,
            )
        else:
            self.logger.info("Clipboard watcher is disabled by config.")

        if queue_sync_enabled:
            queue_worker = QueueSyncWorker(
                config=self.config,
                mode=self.mode,
            )
            self._start_worker_thread(
                name="queue_sync_worker",
                target=queue_worker.run,
            )
        else:
            self.logger.info("Queue sync worker is disabled by config.")

        self.logger.info(
            "Phase 4 active: clipboard watcher queues valid payloads; "
            "queue sync worker calls SyncEngine; SyncEngine is the only business sync entrypoint."
        )

    def _start_worker_thread(self, name: str, target) -> None:
        thread = threading.Thread(
            name=name,
            target=target,
            args=(self.shutdown.event,),
            daemon=False,
        )
        thread.start()
        self.worker_threads.append(thread)
        self.logger.info("Started worker thread: %s", name)

    def _join_worker_threads(self) -> None:
        if not self.worker_threads:
            return

        self.logger.info("Waiting for worker threads to stop.")

        for thread in self.worker_threads:
            thread.join(timeout=10)

            if thread.is_alive():
                self.logger.warning(
                "Worker thread did not stop within timeout: %s",
                thread.name,
                )
            else:
                self.logger.info(
                    "Worker thread stopped: %s",
                    thread.name,
                )

    def _run_idle_loop(self) -> None:
        last_heartbeat_at = 0.0

        while not self.shutdown.is_shutdown_requested():
            now = time.monotonic()

            if now - last_heartbeat_at >= self.heartbeat_seconds:
                self._write_state("IDLE")
                self.logger.info(
                    "Session heartbeat. State=IDLE. Waiting for future workers."
                )
                last_heartbeat_at = now

            self.shutdown.event.wait(timeout=1.0)

    def _write_state(self, status: str) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

        state = {
            "session_id": self.session_id,
            "status": status,
            "mode": self.mode,
            "pid": os.getpid(),
            "project_root": str(self.project_root),
            "config_path": str(self.config.path),
            "target": {
                "name": self.config.get("target.name"),
                "primary_key": self.config.get("target.primary_key"),
            },
            "updated_at": utc_now_iso(),
        }

        temp_file = self.state_file.with_suffix(".tmp")

        with temp_file.open("w", encoding="utf-8") as file:
            json.dump(state, file, indent=2, ensure_ascii=False)

        temp_file.replace(self.state_file)