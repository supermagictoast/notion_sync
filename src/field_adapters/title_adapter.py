from __future__ import annotations

from field_adapters.rich_text_adapter import build_rich_text_array


class TitleAdapter:
    def to_property(self, value) -> dict:
        text = "" if value is None else str(value)
        return {
            "title": build_rich_text_array(text),
        }