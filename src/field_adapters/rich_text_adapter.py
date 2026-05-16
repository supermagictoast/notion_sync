from __future__ import annotations


MAX_RICH_TEXT_CHUNK = 2000


def build_rich_text_array(value: str) -> list[dict]:
    text = "" if value is None else str(value)

    if text == "":
        return []

    chunks = [
        text[index : index + MAX_RICH_TEXT_CHUNK]
        for index in range(0, len(text), MAX_RICH_TEXT_CHUNK)
    ]

    return [
        {
            "type": "text",
            "text": {
                "content": chunk,
            },
        }
        for chunk in chunks
    ]


class RichTextAdapter:
    def to_property(self, value) -> dict:
        text = "" if value is None else str(value)
        return {
            "rich_text": build_rich_text_array(text),
        }