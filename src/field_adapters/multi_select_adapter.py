from __future__ import annotations


class MultiSelectAdapter:
    def to_property(self, value) -> dict:
        if value is None:
            return {"multi_select": []}

        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            values = [str(value)]

        options = []

        for item in values:
            text = str(item).strip()
            if text:
                options.append({"name": text})

        return {
            "multi_select": options,
        }