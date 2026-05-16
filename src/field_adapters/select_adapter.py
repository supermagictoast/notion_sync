from __future__ import annotations


class SelectAdapter:
    def to_property(self, value) -> dict:
        if value is None:
            return {"select": None}

        text = str(value).strip()

        if not text:
            return {"select": None}

        return {
            "select": {
                "name": text,
            }
        }