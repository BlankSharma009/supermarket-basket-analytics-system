"""Create, read, update and delete baskets and their items (FR-14 to FR-17)."""

from __future__ import annotations

from collections.abc import Iterable

from basket_analytics.exceptions import BasketAnalyticsError, NotFoundError, ValidationError
from basket_analytics.ingestion.data_cleaner import item_key, normalise_item_name
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import Basket, BasketLine, Category, Item
from basket_analytics.repositories.ports import BasketRepository
from basket_analytics.services._parsing import (
    parse_date,
    parse_int,
    parse_member_number,
    require_confirmation,
)


class BasketService:
    """Validates user input, calls the repository and records each change.

    The service accepts the loose values a form produces (text or numbers) and
    turns them into typed values before any write. Deletions require an
    explicit ``confirm=True`` so the dashboard must show a confirmation step.
    Every successful or failed write is logged without member numbers.
    """

    def __init__(self, repository: BasketRepository, activity: ActivityLogger) -> None:
        self.repo = repository
        self.activity = activity

    def _run(self, action: str, details: dict[str, object], func, *args, **kwargs):
        try:
            result = func(*args, **kwargs)
        except BasketAnalyticsError as error:
            self.activity.failure(action, error, **details)
            raise
        self.activity.record(action, **details)
        return result

    # -- create -------------------------------------------------------------------

    def create_basket(
        self, member_number: object, purchase_date: object, items: Iterable[object] = ()
    ) -> Basket:
        """Create a basket and, optionally, its items, all or nothing.

        The repository commits each step on its own, so if adding an item
        fails the new basket is deleted again before the error is raised.
        Repeated items in ``items`` are added once with a summed quantity.
        """
        member = parse_member_number(member_number)
        day = parse_date(purchase_date, "Purchase date")
        names = [str(name) for name in items]
        basket = self._run(
            "basket_create", {"lines": len(names)}, self.repo.create_basket, member, day
        )
        try:
            counts: dict[str, int] = {}
            first_spelling: dict[str, str] = {}
            for name in names:
                key = item_key(normalise_item_name(name))
                counts[key] = counts.get(key, 0) + 1
                first_spelling.setdefault(key, name)
            for key, name in first_spelling.items():
                self.repo.add_line(basket.transaction_id, name, counts[key])
        except BasketAnalyticsError as error:
            self.repo.delete_basket(basket.transaction_id)
            self.activity.failure("basket_create_rolled_back", error, basket=basket.transaction_id)
            raise
        return self.repo.get_basket(basket.transaction_id)

    def add_item(self, basket_id: object, item_name: object, quantity: object = 1) -> BasketLine:
        basket = parse_int(basket_id, "Basket id", 1)
        qty = parse_int(quantity, "Quantity", 1, 999)
        if not isinstance(item_name, str):
            raise ValidationError("Item name must be text.")
        return self._run("line_add", {"basket": basket}, self.repo.add_line, basket, item_name, qty)

    # -- read ---------------------------------------------------------------------

    def get_basket(self, basket_ref: object) -> Basket:
        """Find a basket by numeric id or by basket code such as ``1808_2015-07-21``."""
        if isinstance(basket_ref, str) and "_" in basket_ref:
            return self.repo.get_basket_by_code(basket_ref.strip())
        return self.repo.get_basket(parse_int(basket_ref, "Basket id", 1))

    def member_baskets(
        self, member_number: object, limit: object = 100, offset: object = 0
    ) -> list[Basket]:
        return self.repo.list_baskets(
            parse_member_number(member_number),
            parse_int(limit, "Limit", 1, 5000),
            parse_int(offset, "Offset", 0),
        )

    def items(self, category: str | None = None) -> list[Item]:
        return self.repo.list_items(category or None)

    def categories(self) -> list[Category]:
        return self.repo.list_categories()

    def data_version(self) -> tuple[int, ...]:
        """Changes after any import or edit; the dashboard uses it as a cache key."""
        return self.repo.data_version()

    # -- update -------------------------------------------------------------------

    def change_quantity(
        self, line_id: object, quantity: object, expected_version: object
    ) -> BasketLine:
        line = parse_int(line_id, "Line id", 1)
        return self._run(
            "line_quantity",
            {"line": line},
            self.repo.update_line_quantity,
            line,
            parse_int(quantity, "Quantity", 1, 999),
            parse_int(expected_version, "Version", 1),
        )

    def replace_item(
        self, line_id: object, item_name: object, expected_version: object
    ) -> BasketLine:
        line = parse_int(line_id, "Line id", 1)
        if not isinstance(item_name, str):
            raise ValidationError("Item name must be text.")
        return self._run(
            "line_replace",
            {"line": line},
            self.repo.replace_line_item,
            line,
            item_name,
            parse_int(expected_version, "Version", 1),
        )

    def correct_basket(
        self,
        basket_id: object,
        expected_version: object,
        member_number: object | None = None,
        purchase_date: object | None = None,
    ) -> Basket:
        """Change a basket's member and/or date. At least one must be given."""
        if member_number in (None, "") and purchase_date in (None, ""):
            raise ValidationError("Give a new member number or a new date.")
        basket = parse_int(basket_id, "Basket id", 1)
        return self._run(
            "basket_correct",
            {"basket": basket},
            self.repo.update_basket,
            basket,
            parse_int(expected_version, "Version", 1),
            member_number=None
            if member_number in (None, "")
            else parse_member_number(member_number),
            purchase_date=None
            if purchase_date in (None, "")
            else parse_date(purchase_date, "Purchase date"),
        )

    def set_item_category(self, item_name: str, category_name: str) -> Item:
        item = self.repo.get_item(item_name)
        return self._run(
            "item_category",
            {"item": item.item_id, "category": category_name},
            self.repo.set_item_category,
            item.item_id,
            category_name,
            item.row_version,
        )

    def add_alias(self, alias_name: str, item_name: str) -> None:
        self._run("alias_add", {"alias": alias_name}, self.repo.add_alias, alias_name, item_name)

    # -- delete -------------------------------------------------------------------

    def remove_item(
        self, line_id: object, expected_version: object | None = None, *, confirm: bool = False
    ) -> None:
        require_confirmation(confirm, "remove this item from the basket")
        line = parse_int(line_id, "Line id", 1)
        version = None if expected_version is None else parse_int(expected_version, "Version", 1)
        self._run("line_delete", {"line": line}, self.repo.delete_line, line, version)

    def delete_basket(
        self, basket_id: object, expected_version: object | None = None, *, confirm: bool = False
    ) -> int:
        require_confirmation(confirm, "delete this basket and all its items")
        basket = parse_int(basket_id, "Basket id", 1)
        version = None if expected_version is None else parse_int(expected_version, "Version", 1)
        return self._run(
            "basket_delete", {"basket": basket}, self.repo.delete_basket, basket, version
        )

    def erase_member(self, member_number: object, *, confirm: bool = False) -> int:
        """Right to erasure: remove a member and all their baskets."""
        require_confirmation(confirm, "permanently erase this member and all their baskets")
        member = parse_member_number(member_number)
        try:
            removed = self.repo.erase_member(member)
        except NotFoundError as error:
            self.activity.failure("member_erase", error)
            raise
        self.activity.record("member_erase", baskets=removed)  # the number itself is not logged
        return removed
