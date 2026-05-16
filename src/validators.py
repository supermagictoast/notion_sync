from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config_loader import AppConfig


class QueueValidationError(Exception):
    pass


@dataclass(frozen=True)
class ValidatedQueuePayload:
    sync_target: str
    records: list[dict[str, Any]]
    content_hash: str
    source: str
    record_count: int


class QueuePayloadValidator:
    """
    Validates local queue file structure.

    Phase 3 boundary:
    - Validates only the local queue payload and configured field structure.
    - Does not inspect Notion schema.
    - Does not resolve relations.
    - Does not call Notion.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config

        self.expected_target = str(self.config.require("target.name"))
        self.expected_marker = str(
            self.config.get("clipboard.marker", "NOTION_SYNC_RECORD")
        )
        self.primary_key = str(self.config.require("target.primary_key"))
        self.fields = self.config.require("fields")

        if not isinstance(self.fields, dict):
            raise QueueValidationError("Config field 'fields' must be a mapping.")

        self.allow_unknown_record_fields = bool(
            self.config.get("validation.allow_unknown_record_fields", False)
        )

    def validate(self, queue_data: dict[str, Any]) -> ValidatedQueuePayload:
        self._validate_queue_envelope(queue_data)

        payload = queue_data.get("payload")

        if not isinstance(payload, dict):
            raise QueueValidationError("Queue field 'payload' must be an object.")

        self._validate_inner_payload(payload)

        records = payload["records"]

        for index, record in enumerate(records):
            self._validate_record(index=index, record=record)

        return ValidatedQueuePayload(
            sync_target=str(payload["sync_target"]),
            records=records,
            content_hash=str(queue_data["content_hash"]),
            source=str(queue_data.get("source", "unknown")),
            record_count=len(records),
        )

    def _validate_queue_envelope(self, queue_data: dict[str, Any]) -> None:
        required_top_level_fields = [
            "queue_schema_version",
            "source",
            "queued_at",
            "content_hash",
            "sync_marker",
            "sync_target",
            "record_count",
            "payload",
        ]

        for field in required_top_level_fields:
            if field not in queue_data:
                raise QueueValidationError(
                    f"Queue envelope missing required field: {field}"
                )

        if queue_data.get("queue_schema_version") != 1:
            raise QueueValidationError(
                "Unsupported queue_schema_version. Expected 1."
            )

        if queue_data.get("sync_marker") != self.expected_marker:
            raise QueueValidationError(
                f"Invalid queue sync_marker. Expected {self.expected_marker!r}."
            )

        if queue_data.get("sync_target") != self.expected_target:
            raise QueueValidationError(
                f"Invalid queue sync_target. Expected {self.expected_target!r}."
            )

        content_hash = queue_data.get("content_hash")

        if not isinstance(content_hash, str) or not content_hash.strip():
            raise QueueValidationError(
                "Queue field 'content_hash' must be a non-empty string."
            )

    def _validate_inner_payload(self, payload: dict[str, Any]) -> None:
        sync_marker = payload.get("sync_marker")
        sync_target = payload.get("sync_target")
        records = payload.get("records")

        if sync_marker != self.expected_marker:
            raise QueueValidationError(
                f"Payload sync_marker mismatch. Expected {self.expected_marker!r}."
            )

        if sync_target != self.expected_target:
            raise QueueValidationError(
                f"Payload sync_target mismatch. Expected {self.expected_target!r}."
            )

        if not isinstance(records, list):
            raise QueueValidationError("Payload field 'records' must be a list.")

        if not records:
            raise QueueValidationError(
                "Payload field 'records' must contain at least one record."
            )

        for index, record in enumerate(records):
            if not isinstance(record, dict):
                raise QueueValidationError(
                    f"Payload records[{index}] must be an object."
                )

    def _validate_record(self, index: int, record: dict[str, Any]) -> None:
        self._validate_unknown_fields(index, record)
        self._validate_required_fields(index, record)
        self._validate_primary_key(index, record)
        self._validate_field_shapes(index, record)

    def _validate_unknown_fields(self, index: int, record: dict[str, Any]) -> None:
        if self.allow_unknown_record_fields:
            return

        declared_fields = set(self.fields.keys())

        for field_name in record.keys():
            if field_name not in declared_fields:
                raise QueueValidationError(
                    f"records[{index}] contains undeclared field: {field_name}"
                )

    def _validate_required_fields(self, index: int, record: dict[str, Any]) -> None:
        for field_name, field_config in self.fields.items():
            if not isinstance(field_config, dict):
                continue

            required = bool(field_config.get("required", False))

            if not required:
                continue

            if field_name not in record:
                raise QueueValidationError(
                    f"records[{index}] missing required field: {field_name}"
                )

            if self._is_empty_value(record[field_name]):
                raise QueueValidationError(
                    f"records[{index}] required field is empty: {field_name}"
                )

    def _validate_primary_key(self, index: int, record: dict[str, Any]) -> None:
        if self.primary_key not in record:
            raise QueueValidationError(
                f"records[{index}] missing primary key: {self.primary_key}"
            )

        value = record[self.primary_key]

        if self._is_empty_value(value):
            raise QueueValidationError(
                f"records[{index}] primary key is empty: {self.primary_key}"
            )

        if not isinstance(value, (str, int, float)):
            raise QueueValidationError(
                f"records[{index}] primary key must be string or number: "
                f"{self.primary_key}"
            )

    def _validate_field_shapes(self, index: int, record: dict[str, Any]) -> None:
        for field_name, value in record.items():
            field_config = self.fields.get(field_name)

            if not isinstance(field_config, dict):
                continue

            adapter = field_config.get("adapter")

            if field_name == "files_and_media":
                self._validate_files_and_media(index, value, field_config)
                continue

            if adapter in {"rich_text", "title_or_rich_text"}:
                self._validate_text_like(index, field_name, value)
            elif adapter == "path_text":
                self._validate_path_text(index, field_name, value)
            elif adapter == "select":
                self._validate_select(index, field_name, value)
            elif adapter == "select_or_multi_select":
                self._validate_select_or_multi_select(index, field_name, value)
            elif adapter == "relation":
                self._validate_relation_placeholder(index, field_name, value)
            elif adapter == "date":
                self._validate_date_placeholder(index, field_name, value)

    def _validate_files_and_media(
        self,
        index: int,
        value: Any,
        field_config: dict[str, Any],
    ) -> None:
        if field_config.get("upload_file") is True:
            raise QueueValidationError(
                "files_and_media.upload_file must be false. "
                "This architecture records paths only."
            )

        adapter = field_config.get("adapter")

        if adapter != "path_text":
            raise QueueValidationError(
                "files_and_media.adapter must be 'path_text'."
            )

        self._validate_path_text(index, "files_and_media", value)

    def _validate_text_like(self, index: int, field_name: str, value: Any) -> None:
        if value is None:
            return

        if not isinstance(value, str):
            raise QueueValidationError(
                f"records[{index}].{field_name} must be a string or null."
            )

    def _validate_path_text(self, index: int, field_name: str, value: Any) -> None:
        if value is None:
            return

        if isinstance(value, str):
            return

        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return

        raise QueueValidationError(
            f"records[{index}].{field_name} must be a string, list of strings, or null."
        )

    def _validate_select(self, index: int, field_name: str, value: Any) -> None:
        if value is None:
            return

        if not isinstance(value, str):
            raise QueueValidationError(
                f"records[{index}].{field_name} must be a string or null."
            )

    def _validate_select_or_multi_select(
        self,
        index: int,
        field_name: str,
        value: Any,
    ) -> None:
        if value is None:
            return

        if isinstance(value, str):
            return

        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return

        raise QueueValidationError(
            f"records[{index}].{field_name} must be a string, list of strings, or null."
        )

    def _validate_relation_placeholder(
        self,
        index: int,
        field_name: str,
        value: Any,
    ) -> None:
        if value is None:
            return

        if isinstance(value, list):
            return

        raise QueueValidationError(
            f"records[{index}].{field_name} must be a list or null in phase 3."
        )

    def _validate_date_placeholder(
        self,
        index: int,
        field_name: str,
        value: Any,
    ) -> None:
        if value is None:
            return

        if not isinstance(value, str):
            raise QueueValidationError(
                f"records[{index}].{field_name} must be a string or null."
            )

    @staticmethod
    def _is_empty_value(value: Any) -> bool:
        if value is None:
            return True

        if isinstance(value, str) and not value.strip():
            return True

        if isinstance(value, list) and len(value) == 0:
            return True

        return False