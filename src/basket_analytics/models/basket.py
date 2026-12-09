"""Domain records for members, items, baskets and basket lines."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Member:
    member_id: int
    member_number: int
    member_key: str
    row_version: int = 1


@dataclass(frozen=True)
class Category:
    category_id: int
    category_name: str
    category_group: str


@dataclass(frozen=True)
class Item:
    item_id: int
    item_name: str
    row_version: int = 1
    category_name: str = "Uncategorised"


@dataclass(frozen=True)
class BasketLine:
    basket_item_id: int
    item_id: int
    item_name: str
    quantity: int
    row_version: int = 1


@dataclass(frozen=True)
class Basket:
    """One member's purchases on one date. ``lines`` are sorted by item name."""

    transaction_id: int
    basket_code: str
    member_number: int
    purchase_date: date
    row_version: int = 1
    lines: tuple[BasketLine, ...] = field(default_factory=tuple)
    entry_source: str = "manual"  # "import" or "manual"

    @property
    def distinct_items(self) -> int:
        return len(self.lines)

    @property
    def total_quantity(self) -> int:
        return sum(line.quantity for line in self.lines)

    @property
    def item_names(self) -> frozenset[str]:
        return frozenset(line.item_name for line in self.lines)

    @property
    def is_empty(self) -> bool:
        return not self.lines
