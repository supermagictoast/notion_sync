from __future__ import annotations


class DateAdapter:
    def to_property(self, value) -> dict:
        if value is None:
            return {"date": None}

        text = str(value).strip()

        if not text:
            return {"date": None}

        return {
            "date": {
                "start": text,
            }
        }