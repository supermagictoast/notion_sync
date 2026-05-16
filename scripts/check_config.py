from __future__ import annotations

from dotenv import load_dotenv
import argparse
import json
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config_loader import ConfigError, ensure_project_directories, load_config

def load_project_env() -> None:
    token_env_path = PROJECT_ROOT / "token.env"
    default_env_path = PROJECT_ROOT / ".env"

    if token_env_path.exists():
        load_dotenv(dotenv_path=token_env_path, override=False)

    if default_env_path.exists():
        load_dotenv(dotenv_path=default_env_path, override=False)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check notion_sync local config and optionally Notion schema."
    )

    parser.add_argument(
        "--config",
        default="internal_evidence_assets",
        help="Config name or path. Default: internal_evidence_assets",
    )

    parser.add_argument(
        "--check-notion",
        action="store_true",
        help="Also check Notion data source schema. Requires NOTION_TOKEN.",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON output.",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    report: dict[str, Any] = {
        "ok": False,
        "project_root": str(PROJECT_ROOT),
        "config": args.config,
        "checks": [],
        "errors": [],
    }

    try:
        config = load_config(args.config, PROJECT_ROOT)
        report["config_path"] = str(config.path)
        add_check(report, "load_config", True, f"Loaded {config.path}")

        ensure_project_directories(config)
        add_check(report, "ensure_directories", True, "Required directories exist.")

        check_basic_config(config, report)

        if args.check_notion:
            check_notion_schema(config, report)

        report["ok"] = len(report["errors"]) == 0

    except Exception as exc:
        report["errors"].append(
            {
                "check": "fatal",
                "message": str(exc),
                "type": type(exc).__name__,
            }
        )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_text_report(report)

    return 0 if report["ok"] else 1


def add_check(
    report: dict[str, Any],
    name: str,
    ok: bool,
    message: str,
    details: dict[str, Any] | None = None,
) -> None:
    item = {
        "name": name,
        "ok": ok,
        "message": message,
    }

    if details is not None:
        item["details"] = details

    report["checks"].append(item)

    if not ok:
        report["errors"].append(
            {
                "check": name,
                "message": message,
            }
        )


def check_basic_config(config, report: dict[str, Any]) -> None:
    target_name = config.require("target.name")
    primary_key = config.require("target.primary_key")
    fields = config.require("fields")

    add_check(
        report,
        "target",
        True,
        "Target section is present.",
        {
            "target.name": target_name,
            "target.primary_key": primary_key,
            "target.notion_data_source_id": config.get("target.notion_data_source_id"),
            "target.notion_database_id": config.get("target.notion_database_id"),
        },
    )

    if not isinstance(fields, dict):
        add_check(report, "fields", False, "fields must be a mapping.")
        return

    add_check(
        report,
        "fields",
        True,
        "Fields mapping is present.",
        {
            "field_count": len(fields),
            "field_names": list(fields.keys()),
        },
    )

    if primary_key not in fields:
        add_check(
            report,
            "primary_key",
            False,
            f"Primary key {primary_key!r} is not declared under fields.",
        )
    else:
        add_check(
            report,
            "primary_key",
            True,
            f"Primary key {primary_key!r} is declared under fields.",
        )

    files_field = fields.get("files_and_media")

    if not isinstance(files_field, dict):
        add_check(
            report,
            "files_and_media",
            False,
            "files_and_media must be configured as a field mapping.",
        )
        return

    upload_file = files_field.get("upload_file", False)
    adapter = files_field.get("adapter")

    if upload_file is True:
        add_check(
            report,
            "files_and_media.upload_file",
            False,
            "files_and_media.upload_file must be false.",
        )
    else:
        add_check(
            report,
            "files_and_media.upload_file",
            True,
            "files_and_media.upload_file is false.",
        )

    if adapter != "path_text":
        add_check(
            report,
            "files_and_media.adapter",
            False,
            "files_and_media.adapter must be path_text.",
        )
    else:
        add_check(
            report,
            "files_and_media.adapter",
            True,
            "files_and_media uses path_text adapter.",
        )

    directories = {
        "queue.pending_dir": str(config.resolve_path("queue.pending_dir")),
        "queue.processing_dir": str(config.resolve_path("queue.processing_dir")),
        "queue.done_dir": str(config.resolve_path("queue.done_dir")),
        "queue.error_dir": str(config.resolve_path("queue.error_dir")),
        "runtime.base_dir": str(config.resolve_path("runtime.base_dir")),
        "logs.base_dir": str(config.resolve_path("logs.base_dir")),
        "inputs.base_dir": str(config.resolve_path("inputs.base_dir")),
    }

    add_check(
        report,
        "directories",
        True,
        "Directory paths resolved.",
        directories,
    )


def check_notion_schema(config, report: dict[str, Any]) -> None:
    from notion_client import NotionClient
    from schema_reader import SchemaReader

    client = NotionClient(config)
    data_source_id = client.resolve_data_source_id()

    reader = SchemaReader(
        config=config,
        notion_client=client,
    )

    schema = reader.load_and_validate(data_source_id)

    mapped_fields: dict[str, Any] = {}
    fields = config.require("fields")

    for input_field, field_config in fields.items():
        if not isinstance(field_config, dict):
            continue

        notion_field = str(field_config.get("notion_field", input_field))
        mapped_fields[input_field] = {
            "notion_field": notion_field,
            "notion_type": schema.property_type(notion_field),
            "adapter": field_config.get("adapter"),
        }

    add_check(
        report,
        "notion_schema",
        True,
        "Notion data source schema validated.",
        {
            "data_source_id": data_source_id,
            "mapped_fields": mapped_fields,
        },
    )


def print_text_report(report: dict[str, Any]) -> None:
    print("")
    print("notion_sync config check")
    print("=" * 32)
    print(f"Project root: {report.get('project_root')}")
    print(f"Config:       {report.get('config_path', report.get('config'))}")
    print("")

    for item in report["checks"]:
        icon = "OK" if item["ok"] else "FAIL"
        print(f"[{icon}] {item['name']}: {item['message']}")

        details = item.get("details")
        if isinstance(details, dict):
            for key, value in details.items():
                print(f"      {key}: {value}")

    print("")

    if report["errors"]:
        print("Errors:")
        for error in report["errors"]:
            print(f"- {error.get('check')}: {error.get('message')}")
    else:
        print("No errors.")

    print("")
    print(f"Result: {'OK' if report['ok'] else 'FAILED'}")


if __name__ == "__main__":
    raise SystemExit(main())