from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path


def setup_logging(log_dir: Path, debug: bool = False) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)

    level = logging.DEBUG if debug else logging.INFO
    date_token = datetime.now().strftime("%Y%m%d")

    session_log = log_dir / f"session_{date_token}.log"
    error_log = log_dir / f"error_{date_token}.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)

    session_file_handler = logging.FileHandler(
        session_log,
        encoding="utf-8",
    )
    session_file_handler.setLevel(level)
    session_file_handler.setFormatter(formatter)

    error_file_handler = logging.FileHandler(
        error_log,
        encoding="utf-8",
    )
    error_file_handler.setLevel(logging.ERROR)
    error_file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(session_file_handler)
    root_logger.addHandler(error_file_handler)