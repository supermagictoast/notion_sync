from __future__ import annotations

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from cli import parse_args
from config_loader import ConfigError, ensure_project_directories, load_config
from logger_setup import setup_logging
from session_manager import SessionManager


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_project_env(project_root: Path) -> None:
    """
    Load local token/config environment files.

    token.env is intentionally supported because this project keeps
    NOTION_TOKEN there instead of relying on a system-level environment variable.
    """
    token_env_path = project_root / "token.env"
    default_env_path = project_root / ".env"

    if token_env_path.exists():
        load_dotenv(dotenv_path=token_env_path, override=False)

    if default_env_path.exists():
        load_dotenv(dotenv_path=default_env_path, override=False)


def main(argv: list[str] | None = None) -> int:
    project_root = get_project_root()
    load_project_env(project_root)

    args = parse_args(argv)

    try:
        config = load_config(args.config, project_root)
        ensure_project_directories(config)

        log_dir = config.resolve_path("logs.base_dir")
        setup_logging(log_dir=log_dir, debug=args.debug)

        logger = logging.getLogger(__name__)
        logger.info("Loaded config: %s", config.path)
        logger.info("Project root: %s", project_root)

        if args.command == "session":
            manager = SessionManager(
                config=config,
                mode=args.mode,
                project_root=project_root,
            )
            manager.run()
            return 0

        logger.error("Unsupported command: %s", args.command)
        return 2

    except ConfigError as exc:
        print(f"[CONFIG ERROR] {exc}", file=sys.stderr)
        return 2

    except KeyboardInterrupt:
        print("\nSession interrupted.", file=sys.stderr)
        return 130

    except Exception as exc:
        logging.getLogger(__name__).exception("Fatal error: %s", exc)
        print(f"[FATAL ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())