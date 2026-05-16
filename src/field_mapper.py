from __future__ import annotations

import logging
from typing import Any

from config_loader import AppConfig
from field_adapters.date_adapter import DateAdapter
from field_adapters.multi_select_adapter import MultiSelectAdapter
from field_adapters.path_text_adapter import PathTextAdapter
from field_adapters.relation_adapter import RelationAdapter
from field_adapters.rich_text_adapter import RichTextAdapter
from field_adapters.select_adapter import SelectAdapter
from field_adapters.title_adapter import TitleAdapter
from schema_reader import DataSourceSchema


class FieldMappingError(Exception):
    pass


class FieldMapper:
    """
    Converts internal record fields to Notion page property payload.

    Hard boundary:
    - No Notion API calls.
    - No clipboard access.
    - No file upload.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        self.fields = self.config.require("fields")
        self.clear_empty_values = bool(
            self.config.get("sync.clear_empty_values", False)
        )

        self.title_adapter = TitleAdapter()
        self.rich_text_adapter = RichTextAdapter()
        self.select_adapter = SelectAdapter()
        self.multi_select_adapter = MultiSelectAdapter()
        self.date_adapter = DateAdapter()
        self.relation_adapter = RelationAdapter()
        self.path_text_adapter = PathTextAdapter()

    def map_record(
        self,
        record: dict[str, Any],
        schema: DataSourceSchema,
    ) -> dict[str, Any]:
        properties: dict[str, Any] = {}

        for input_field, value in record.items():
            field_config = self.fields.get(input_field)

            if not isinstance(field_config, dict):
                raise FieldMappingError(
                    f"Record contains undeclared field: {input_field}"
                )

            required = bool(field_config.get("required", False))

            if (
                not self.clear_empty_values
                and not required
                and self._is_empty_value(value)
            ):
                self.logger.debug(
                    "Skipping empty optional field: %s",
                    input_field,
                )
                continue

            notion_field = str(field_config.get("notion_field", input_field))
            notion_type = schema.property_type(notion_field)
            adapter_name = str(field_config.get("adapter", ""))

            properties[notion_field] = self._map_one_field(
                input_field=input_field,
                value=value,
                adapter_name=adapter_name,
                notion_type=notion_type,
            )

        if not properties:
            raise FieldMappingError("No Notion properties generated from record.")

        return properties

    def _map_one_field(
        self,
        input_field: str,
        value: Any,
        adapter_name: str,
        notion_type: str,
    ) -> dict[str, Any]:
        if input_field == "files_and_media":
            if adapter_name != "path_text":
                raise FieldMappingError(
                    "files_and_media must use path_text adapter."
                )

            if notion_type == "files":
                raise FieldMappingError(
                    "files_and_media cannot map to Notion files property. "
                    "Path text only."
                )

            return self.path_text_adapter.to_property(
                value=value,
                notion_type=notion_type,
            )

        if adapter_name == "title_or_rich_text":
            if notion_type == "title":
                return self.title_adapter.to_property(value)

            if notion_type == "rich_text":
                return self.rich_text_adapter.to_property(value)

            raise FieldMappingError(
                f"title_or_rich_text cannot map to Notion type: {notion_type}"
            )

        if adapter_name == "rich_text":
            return self.rich_text_adapter.to_property(value)

        if adapter_name == "path_text":
            return self.path_text_adapter.to_property(
                value=value,
                notion_type=notion_type,
            )

        if adapter_name == "select":
            return self.select_adapter.to_property(value)

        if adapter_name == "multi_select":
            return self.multi_select_adapter.to_property(value)

        if adapter_name == "select_or_multi_select":
            if notion_type == "select":
                return self.select_adapter.to_property(value)

            if notion_type == "multi_select":
                return self.multi_select_adapter.to_property(value)

            raise FieldMappingError(
                f"select_or_multi_select cannot map to Notion type: {notion_type}"
            )

        if adapter_name == "date":
            return self.date_adapter.to_property(value)

        if adapter_name == "relation":
            return self.relation_adapter.to_property(value)

        raise FieldMappingError(
            f"Unsupported adapter for field {input_field}: {adapter_name}"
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