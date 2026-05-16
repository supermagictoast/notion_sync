from __future__ import annotations

from field_adapters.rich_text_adapter import RichTextAdapter
from field_adapters.title_adapter import TitleAdapter


class PathTextAdapter:
    """
    Stores local paths as plain text.

    Hard boundary:
    - No file upload.
    - No file reading.
    - No path existence check.
    - No Notion file object generation.
    """

    def __init__(self) -> None:
        self.rich_text_adapter = RichTextAdapter()
        self.title_adapter = TitleAdapter()

    def to_property(self, value, notion_type: str) -> dict:
        text = self._normalize_path_value(value)

        if notion_type == "title":
            return self.title_adapter.to_property(text)

        return self.rich_text_adapter.to_property(text)

    def _normalize_path_value(self, value) -> str:
        if value is None:
            return ""

        if isinstance(value, list):
            return "\n".join(str(item) for item in value if str(item).strip())

        return str(value)