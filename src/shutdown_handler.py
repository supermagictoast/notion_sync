from __future__ import annotations

import logging
import signal
import threading
from types import FrameType


class ShutdownController:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._logger = logging.getLogger(__name__)

    @property
    def event(self) -> threading.Event:
        return self._event

    def is_shutdown_requested(self) -> bool:
        return self._event.is_set()

    def request_shutdown(self, reason: str) -> None:
        if not self._event.is_set():
            self._logger.info("Shutdown requested: %s", reason)
            self._event.set()

    def register_signal_handlers(self) -> None:
        def handler(signum: int, frame: FrameType | None) -> None:
            signal_name = signal.Signals(signum).name
            self.request_shutdown(signal_name)

        signal.signal(signal.SIGINT, handler)

        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, handler)