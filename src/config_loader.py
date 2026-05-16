from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise RuntimeError(
        "PyYAML is required. Install it with: pip install pyyaml"
    ) from exc


class ConfigError(Exception):
    pass


DEFAULT_CONFIG: dict[str, Any] = {
    "session": {
        "long_running": True,
        "use_session_lock": True,
        "lock_file": "runtime/session.lock",
        "state_file": "runtime/session_state.json",
        "heartbeat_seconds": 60,
        "graceful_shutdown": True,
    },
    "clipboard": {
        "enabled": True,
        "poll_seconds": 2,
        "require_marker": True,
        "marker": "NOTION_SYNC_RECORD",
        "accepted_formats": ["json"],
        "ignore_unmarked_content": True,
    },
    "queue": {
        "base_dir": "queue",
        "pending_dir": "queue/pending",
        "processing_dir": "queue/processing",
        "done_dir": "queue/done",
        "error_dir": "queue/error",
        "atomic_write": True,
        "duplicate_clipboard_hash_policy": "skip",
    },
    "runtime": {
        "base_dir": "runtime",
        "clipboard_state_file": "runtime/clipboard_state.json",
        "processed_clipboard_hashes_file": "runtime/processed_clipboard_hashes.json",
        "sync_state_file": "runtime/sync_state.json",
    },
    "logs": {
        "base_dir": "logs",
        "session_log_prefix": "session",
        "error_log_prefix": "error",
    },
    "inputs": {
        "base_dir": "inputs",
        "manual_fallback_input": "inputs/manual_fallback_input.json",
    },
    "sync": {
        "poll_seconds": 5,
        "write_mode": "preview",
        "allow_create": True,
        "allow_update": True,
        "stop_on_schema_mismatch": True,
        "stop_on_duplicate_primary_key": True,
        "move_failed_records_to_error": True,
    },
}


@dataclass(frozen=True)
class AppConfig:
    path: Path
    project_root: Path
    raw: dict[str, Any]

    def get(self, dotted_path: str, default: Any = None) -> Any:
        current: Any = self.raw
        for part in dotted_path.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def require(self, dotted_path: str) -> Any:
        value = self.get(dotted_path)
        if value is None:
            raise ConfigError(f"Missing required config value: {dotted_path}")
        return value

    def resolve_path(self, dotted_path: str) -> Path:
        value = self.require(dotted_path)
        path = Path(str(value))
        if path.is_absolute():
            return path
        return self.project_root / path


def load_config(config_name_or_path: str, project_root: Path) -> AppConfig:
    config_path = resolve_config_path(config_name_or_path, project_root)

    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as file:
        loaded = yaml.safe_load(file) or {}

    if not isinstance(loaded, dict):
        raise ConfigError(f"Config file must contain a YAML mapping: {config_path}")

    merged = deep_merge(DEFAULT_CONFIG, loaded)
    config = AppConfig(
        path=config_path,
        project_root=project_root,
        raw=merged,
    )

    validate_config(config)
    return config


def resolve_config_path(config_name_or_path: str, project_root: Path) -> Path:
    raw = Path(config_name_or_path)

    if raw.suffix in {".yaml", ".yml"} or raw.parent != Path("."):
        return raw if raw.is_absolute() else project_root / raw

    return project_root / "configs" / f"{config_name_or_path}.yaml"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}

    for key, value in base.items():
        if isinstance(value, dict):
            result[key] = deep_merge(value, {})
        else:
            result[key] = value

    for key, value in override.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value

    return result


def validate_config(config: AppConfig) -> None:
    required_paths = [
        "target.name",
        "target.notion_database_id",
        "target.primary_key",
        "session.lock_file",
        "session.state_file",
        "queue.pending_dir",
        "queue.processing_dir",
        "queue.done_dir",
        "queue.error_dir",
        "logs.base_dir",
        "runtime.base_dir",
        "fields",
    ]

    for path in required_paths:
        config.require(path)

    if not isinstance(config.get("fields"), dict):
        raise ConfigError("Config value 'fields' must be a mapping.")

    primary_key = config.require("target.primary_key")
    fields = config.require("fields")

    if primary_key not in fields:
        raise ConfigError(
            f"Primary key '{primary_key}' is not declared under fields."
        )

    files_field = fields.get("files_and_media")
    if isinstance(files_field, dict):
        upload_file = files_field.get("upload_file", False)
        adapter = files_field.get("adapter")
        if upload_file is True:
            raise ConfigError(
                "files_and_media.upload_file must be false in this architecture."
            )
        if adapter != "path_text":
            raise ConfigError(
                "files_and_media.adapter must be 'path_text'. "
                "This field is path-record-only, not file-upload."
            )


def ensure_project_directories(config: AppConfig) -> None:
    directory_keys = [
        "queue.base_dir",
        "queue.pending_dir",
        "queue.processing_dir",
        "queue.done_dir",
        "queue.error_dir",
        "runtime.base_dir",
        "logs.base_dir",
        "inputs.base_dir",
    ]

    for key in directory_keys:
        path = config.resolve_path(key)
        path.mkdir(parents=True, exist_ok=True)