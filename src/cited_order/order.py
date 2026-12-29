"""The order itself: a stable sort of the seeded order by cited-by count, highest first."""
from __future__ import annotations


def cited_order(seeded_ids: list[str], counts: dict[str, int | None]) -> list[str]:
    """``seeded_ids`` by descending count; equal counts keep their seeded order. A missing or None count is 0."""
    return sorted(seeded_ids, key=lambda i: -(counts.get(i) or 0))        # sorted() is stable


def cited_order_groups(groups: list[list[str]], counts: dict[str, int | None]) -> list[str]:
    """Each group ordered within itself, the groups kept in the order given (pool 8: the top group first)."""
    return [i for group in groups for i in cited_order(group, counts)]
