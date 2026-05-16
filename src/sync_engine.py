from __future__ import annotations

import logging
from typing import Any

from config_loader import AppConfig
from field_mapper import FieldMapper
from notion_client import NotionClient
from schema_reader import DataSourceSchema, SchemaReader


class SyncEngineError(Exception):
    pass


class SyncEngine:
    """
    Business sync entrypoint.

    Responsibilities:
    - In preview mode: return a dry-run result without Notion writes.
    - In confirm mode: return a confirmation-required result without Notion writes.
    - In auto mode: create or update Notion pages through NotionClient.

    Boundary:
    - Does not read clipboard.
    - Does not move queue files.
    - Does not upload files.
    - Does not manage worker lifecycle.
    """

    VALID_MODES = {"preview", "confirm", "auto"}

    def __init__(self, config: AppConfig, mode: str) -> None:
        self.config = config
        self.mode = mode
        self.logger = logging.getLogger(__name__)

        if self.mode not in self.VALID_MODES:
            raise SyncEngineError(f"Unsupported sync mode: {self.mode}")

        self.primary_key = str(self.config.require("target.primary_key"))
        self.fields = self.config.require("fields")

        if not isinstance(self.fields, dict):
            raise SyncEngineError("Config field 'fields' must be a mapping.")

        self.primary_field_config = self.fields.get(self.primary_key)

        if not isinstance(self.primary_field_config, dict):
            raise SyncEngineError(
                f"Primary key {self.primary_key!r} is not declared under fields."
            )

        self.notion_client: NotionClient | None = None
        self.schema_reader: SchemaReader | None = None
        self.field_mapper: FieldMapper | None = None
        self.data_source_id: str | None = None
        self.schema: DataSourceSchema | None = None

    def sync_queue_data(self, queue_data: dict[str, Any]) -> dict[str, Any]:
        """
        Sync a validated queue file payload.

        The queue worker is responsible for local validation before calling this.
        This method still checks the minimal shape it needs.
        """
        try:
            payload = queue_data.get("payload")

            if not isinstance(payload, dict):
                raise SyncEngineError("Queue payload must be an object.")

            records = payload.get("records")

            if not isinstance(records, list) or not records:
                raise SyncEngineError("Queue payload records must be a non-empty list.")

            if self.mode == "preview":
                return self._preview(records)

            if self.mode == "confirm":
                return self._confirm_required(records)

            if self.mode == "auto":
                return self._auto_sync(records)

            raise SyncEngineError(f"Unsupported sync mode: {self.mode}")

        except SyncEngineError:
            raise

        except Exception as exc:
            raise SyncEngineError(str(exc)) from exc

    def _preview(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        planned_records = []

        for index, record in enumerate(records):
            planned_records.append(
                {
                    "index": index,
                    "primary_key": self._record_primary_key_value(record),
                    "planned_action": "preview_only",
                    "write_performed": False,
                }
            )

        return {
            "mode": self.mode,
            "write_performed": False,
            "record_count": len(records),
            "records": planned_records,
            "note": "Preview mode does not perform Notion writes.",
        }

    def _confirm_required(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        planned_records = []

        for index, record in enumerate(records):
            planned_records.append(
                {
                    "index": index,
                    "primary_key": self._record_primary_key_value(record),
                    "planned_action": "confirmation_required",
                    "write_performed": False,
                }
            )

        return {
            "mode": self.mode,
            "write_performed": False,
            "requires_confirmation": True,
            "record_count": len(records),
            "records": planned_records,
            "note": (
                "Confirm mode is intentionally non-writing in this minimal build. "
                "Use auto mode when the workflow is ready to write."
            ),
        }

    def _auto_sync(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        self._ensure_notion_ready()

        assert self.notion_client is not None
        assert self.field_mapper is not None
        assert self.schema is not None
        assert self.data_source_id is not None

        synced_records = []

        for index, record in enumerate(records):
            synced_records.append(
                self._sync_one_record(
                    index=index,
                    record=record,
                    data_source_id=self.data_source_id,
                    schema=self.schema,
                )
            )

        return {
            "mode": self.mode,
            "write_performed": True,
            "data_source_id": self.data_source_id,
            "record_count": len(records),
            "records": synced_records,
        }

    def _ensure_notion_ready(self) -> None:
        if (
            self.notion_client is not None
            and self.schema_reader is not None
            and self.field_mapper is not None
            and self.data_source_id is not None
            and self.schema is not None
        ):
            return

        self.notion_client = NotionClient(self.config)
        self.data_source_id = self.notion_client.resolve_data_source_id()

        self.schema_reader = SchemaReader(
            config=self.config,
            notion_client=self.notion_client,
        )
        self.schema = self.schema_reader.load_and_validate(self.data_source_id)

        self.field_mapper = FieldMapper(self.config)

    def _sync_one_record(
        self,
        index: int,
        record: dict[str, Any],
        data_source_id: str,
        schema: DataSourceSchema,
    ) -> dict[str, Any]:
        assert self.notion_client is not None
        assert self.field_mapper is not None

        primary_value = self._record_primary_key_value(record)
        primary_notion_field = self._primary_notion_field_name()
        primary_notion_type = schema.property_type(primary_notion_field)

        if primary_notion_type not in {"title", "rich_text"}:
            raise SyncEngineError(
                "Primary key lookup currently supports only title or rich_text "
                f"Notion fields. Field={primary_notion_field!r}, "
                f"type={primary_notion_type!r}"
            )

        properties = self.field_mapper.map_record(record, schema)

        matched_pages = self.notion_client.find_pages_by_property_equals(
            data_source_id=data_source_id,
            property_name=primary_notion_field,
            property_type=primary_notion_type,
            value=primary_value,
            page_size=3,
        )

        if len(matched_pages) > 1:
            raise SyncEngineError(
                f"Primary key is not unique in Notion. "
                f"{self.primary_key}={primary_value!r}, matches={len(matched_pages)}"
            )

        if len(matched_pages) == 1:
            page = matched_pages[0]
            page_id = page.get("id")

            if not isinstance(page_id, str) or not page_id.strip():
                raise SyncEngineError("Matched Notion page has no valid id.")

            response = self.notion_client.update_page(
                page_id=page_id,
                properties=properties,
            )

            return {
                "index": index,
                "primary_key": primary_value,
                "action": "update",
                "page_id": response.get("id", page_id),
                "write_performed": True,
            }

        response = self.notion_client.create_page(
            data_source_id=data_source_id,
            properties=properties,
        )

        return {
            "index": index,
            "primary_key": primary_value,
            "action": "create",
            "page_id": response.get("id"),
            "write_performed": True,
        }

    def _primary_notion_field_name(self) -> str:
        return str(
            self.primary_field_config.get(
                "notion_field",
                self.primary_key,
            )
        )

    def _record_primary_key_value(self, record: dict[str, Any]) -> str:
        value = record.get(self.primary_key)

        if value is None:
            raise SyncEngineError(
                f"Record is missing primary key: {self.primary_key}"
            )

        text = str(value).strip()

        if not text:
            raise SyncEngineError(
                f"Record primary key is empty: {self.primary_key}"
            )

        return text