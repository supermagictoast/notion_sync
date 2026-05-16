from __future__ import annotations

from resolvers.relation_resolver import RelationResolver


class RelationAdapter:
    def __init__(self, resolver: RelationResolver | None = None) -> None:
        self.resolver = resolver or RelationResolver()

    def to_property(self, value) -> dict:
        return {
            "relation": self.resolver.resolve_many(value),
        }