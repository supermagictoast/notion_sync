from __future__ import annotations

import re
from typing import Any


class RelationResolveError(Exception):
    pass


PAGE_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?"
    r"[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$"
)


class RelationResolver:
    """
    Phase 4 relation resolver.

    Supported now:
    - Empty list.
    - List of page_id strings.
    - List of objects with {"id": "..."}.

    Not supported yet:
    - Resolving human-readable names to page IDs.
    - Searching another Notion data source by title.

    This resolver does not upload files and does not read clipboard.
    """

    def resolve_many(self, value: Any) -> list[dict[str, str]]:
        if value is None:
            return []

        if value == "":
            return []

        if not isinstance(value, list):
            raise RelationResolveError(
                "Relation value must be a list of page IDs or objects with id."
            )

        resolved: list[dict[str, str]] = []

        for item in value:
            page_id = self._extract_page_id(item)
            resolved.append({"id": page_id})

        return resolved

    def _extract_page_id(self, item: Any) -> str:
        if isinstance(item, str):
            candidate = item.strip()
        elif isinstance(item, dict) and item.get("id"):
            candidate = str(item["id"]).strip()
        else:
            raise RelationResolveError(
                f"Unsupported relation item. Expected page_id string or object with id. Got: {item!r}"
            )

        if not PAGE_ID_RE.match(candidate):
            raise RelationResolveError(
                f"Relation item is not a valid Notion page id: {candidate!r}"
            )

        return candidate