from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from config_loader import AppConfig
from notion_client import NotionClient


class SchemaMismatchError(Exception):
    pass


@dataclass(frozen=True)
class DataSourceSchema:
    data_source_id: str
    properties: dict[str, dict[str, Any]]

    def get_property(self, notion_field_name: str) -> dict[str, Any]:
        property_schema = self.properties.get(notion_field_name)

        if not isinstance(property_schema, dict):
            raise SchemaMismatchError(
                f"Notion field does not exist in data source schema: {notion_field_name}"
            )

        return property_schema

    def property_type(self, notion_field_name: str) -> str:
        property_schema = self.get_property(notion_field_name)
        property_type = property_schema.get("type")

        if not isinstance(property_type, str):
            raise SchemaMismatchError(
                f"Notion field has no valid type: {notion_field_name}"
            )

        return property_type


class SchemaReader:
    """
    Reads and validates Notion data source schema.

    This module may use NotionClient indirectly, but only for schema reading.
    It does not perform row create/update.
    """

    COMPATIBLE_TYPES: dict[str, set[str]] = {
        "title_or_rich_text": {"title", "rich_text"},
        "rich_text": {"rich_text"},
        "path_text": {"rich_text", "title"},
        "select": {"select"},
        "multi_select": {"multi_select"},
        "select_or_multi_select": {"select", "multi_select"},
        "date": {"date"},
        "relation": {"relation"},
    }

    def __init__(
        self,
        config: AppConfig,
        notion_client: NotionClient,
    ) -> None:
        self.config = config
        self.notion_client = notion_client
        self.logger = logging.getLogger(__name__)

    def load_schema(self, data_source_id: str) -> DataSourceSchema:
        raw = self.notion_client.retrieve_data_source(data_source_id)
        properties = raw.get("properties")

        if not isinstance(properties, dict):
            raise SchemaMismatchError(
                "Data source schema response does not contain properties object."
            )

        normalized: dict[str, dict[str, Any]] = {}

        for field_name, field_schema in properties.items():
            if isinstance(field_name, str) and isinstance(field_schema, dict):
                normalized[field_name] = field_schema

        return DataSourceSchema(
            data_source_id=data_source_id,
            properties=normalized,
        )

    def load_and_validate(self, data_source_id: str) -> DataSourceSchema:
        schema = self.load_schema(data_source_id)
        self.validate_configured_fields(schema)
        return schema

    def validate_configured_fields(self, schema: DataSourceSchema) -> None:
        fields = self.config.require("fields")

        if not isinstance(fields, dict):
            raise SchemaMismatchError("Config 'fields' must be a mapping.")

        for input_field, field_config in fields.items():
            if not isinstance(field_config, dict):
                raise SchemaMismatchError(
                    f"Field config must be a mapping: {input_field}"
                )

            notion_field = str(field_config.get("notion_field", input_field))
            adapter = str(field_config.get("adapter", ""))

            notion_type = schema.property_type(notion_field)

            if input_field == "files_and_media":
                self._validate_files_and_media(
                    notion_field=notion_field,
                    notion_type=notion_type,
                    field_config=field_config,
                )
                continue

            allowed_types = self.COMPATIBLE_TYPES.get(adapter)

            if not allowed_types:
                raise SchemaMismatchError(
                    f"Unsupported adapter for field {input_field}: {adapter}"
                )

            if notion_type not in allowed_types:
                raise SchemaMismatchError(
                    f"Field type mismatch for {input_field}. "
                    f"Notion field={notion_field}, adapter={adapter}, "
                    f"Notion type={notion_type}, allowed={sorted(allowed_types)}"
                )

    def _validate_files_and_media(
        self,
        notion_field: str,
        notion_type: str,
        field_config: dict[str, Any],
    ) -> None:
        if notion_type == "files":
            raise SchemaMismatchError(
                "files_and_media is detected as Notion files type. "
                "Current architecture only allows path text. "
                "Change this Notion field to rich_text/title or create a separate path field."
            )

        if field_config.get("upload_file") is True:
            raise SchemaMismatchError(
                "files_and_media.upload_file must be false."
            )

        adapter = field_config.get("adapter")

        if adapter != "path_text":
            raise SchemaMismatchError(
                "files_and_media.adapter must be path_text."
            )

        if notion_type not in {"rich_text", "title"}:
            raise SchemaMismatchError(
                "files_and_media must map to a text-compatible Notion field. "
                f"Got Notion type: {notion_type}"
            )