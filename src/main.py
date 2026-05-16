from __future__ import annotations

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv
# 在 main 函数的最开始处调用它
def main(argv: list[str] | None = None) -> int:
    load_dotenv()  # <-- 新增这一行：启动时自动把 .env 里的密码加载到系统内存中
    
    project_root = get_project_root()
    # ... 后面的代码保持不变 ...

from cli import parse_args
from config_loader import ConfigError, ensure_project_directories, load_config
from logger_setup import setup_logging
from session_manager import SessionManager


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    project_root = get_project_root()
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