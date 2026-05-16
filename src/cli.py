from __future__ import annotations

import argparse


VALID_WRITE_MODES = ("preview", "confirm", "auto")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="notion_sync",
        description=(
            "Manual long-running local Notion sync session. "
            "Phase 1 only starts and manages the session lifecycle."
        ),
    )

    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug-level logging.",
    )

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    session_parser = subparsers.add_parser(
        "session",
        help="Start a long-running sync session. This does not exit until manually stopped.",
    )

    session_parser.add_argument(
        "--config",
        required=True,
        help=(
            "Config name or path. Example: internal_evidence_assets "
            "will load configs/internal_evidence_assets.yaml"
        ),
    )

    session_parser.add_argument(
        "--mode",
        choices=VALID_WRITE_MODES,
        default="preview",
        help="Write mode for later sync phases. Phase 1 stores it in session state only.",
    )

    return parser.parse_args(argv)