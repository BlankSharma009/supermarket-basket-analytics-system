"""Records: create, read, update and delete baskets and items (FR-11 to FR-17).

Every change goes through ``BasketService``, which validates the input and
records the action in the activity log. Updates send the row version that
was shown on screen, so a change made meanwhile by another session is
refused instead of silently overwritten. Deletions need a ticked
confirmation.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from basket_analytics.frontend.components import guarded, metric_row, page_header, table
from basket_analytics.frontend.state import services
from basket_analytics.models import Basket

_FLASH = "records_flash"
_BASKET = "records_basket_id"


def _done(message: str, basket_id: int | None = None) -> None:
    """Remember a success message and rerun, so the page shows fresh data."""
    st.session_state[_FLASH] = message
    if basket_id is not None:
        st.session_state[_BASKET] = basket_id
    st.rerun()


def _item_names() -> list[str]:
    return [item.item_name for item in services().baskets.items()]


def render() -> None:
    page_header(
        "Records",
        "Find, create, correct and delete baskets and their items. Member numbers are "
        "visible here because record management needs them; every change is logged without them.",
    )
    if message := st.session_state.pop(_FLASH, None):
        st.success(message)

    find, create, member, items, erase = st.tabs(
        [
            "Find and edit a basket",
            "New basket",
            "Member baskets",
            "Items and categories",
            "Erase a member",
        ]
    )
    with find:
        _find_and_edit()
    with create:
        _create()
    with member:
        _member_baskets()
    with items:
        _items_and_categories()
    with erase:
        _erase_member()


# -- find and edit ---------------------------------------------------------------------


def _find_and_edit() -> None:
    app = services()
    with st.form("find_basket"):
        reference = st.text_input(
            "Basket id or basket code",
            placeholder="for example 1 or 1808_2015-07-21",
            value=str(st.session_state.get(_BASKET, "")),
        )
        if st.form_submit_button("Find", icon=":material/search:"):
            with guarded("basket_find"):
                st.session_state[_BASKET] = app.baskets.get_basket(reference).transaction_id

    basket_id = st.session_state.get(_BASKET)
    if basket_id is None:
        return
    basket: Basket | None = None
    with guarded("basket_get"):
        basket = app.baskets.get_basket(basket_id)
    if basket is None:
        st.session_state.pop(_BASKET, None)
        return

    metric_row(
        {
            "Basket id": basket.transaction_id,
            "Member": str(basket.member_number),
            "Date": basket.purchase_date.isoformat(),
            "Source": basket.entry_source,
        }
    )
    st.caption(f"Basket code `{basket.basket_code}`, version {basket.row_version}")
    lines = pd.DataFrame(
        [
            {
                "line id": line.basket_item_id,
                "item": line.item_name,
                "quantity": line.quantity,
                "version": line.row_version,
            }
            for line in basket.lines
        ]
    )
    table(lines)
    labels = {
        line.basket_item_id: f"{line.item_name} (quantity {line.quantity})" for line in basket.lines
    }
    by_id = {line.basket_item_id: line for line in basket.lines}

    add, quantity, replace, remove, correct, delete = st.tabs(
        [
            "Add item",
            "Change quantity",
            "Replace item",
            "Remove item",
            "Correct basket",
            "Delete basket",
        ]
    )
    with add, st.form("add_item"):
        name = st.selectbox(
            "Item",
            _item_names(),
            index=None,
            accept_new_options=True,
            placeholder="Choose an item or type a new one",
        )
        qty = st.number_input("Quantity", 1, 999, 1)
        if st.form_submit_button("Add item", type="primary"):
            with guarded("line_add"):
                app.baskets.add_item(basket.transaction_id, name, int(qty))
                _done(f"Added {name}.")

    if not basket.lines:
        st.info("This basket has no items.")
    else:
        with quantity, st.form("change_quantity"):
            line_id = st.selectbox("Line", list(labels), format_func=labels.get, key="qty_line")
            qty = st.number_input("New quantity", 1, 999, 1)
            if st.form_submit_button("Save quantity", type="primary"):
                with guarded("line_quantity"):
                    app.baskets.change_quantity(line_id, int(qty), by_id[line_id].row_version)
                    _done("Quantity updated.")
        with replace, st.form("replace_item"):
            line_id = st.selectbox("Line", list(labels), format_func=labels.get, key="replace_line")
            name = st.selectbox(
                "Replace with",
                _item_names(),
                index=None,
                accept_new_options=True,
                placeholder="Choose an item or type a new one",
            )
            if st.form_submit_button("Replace item", type="primary"):
                with guarded("line_replace"):
                    app.baskets.replace_item(line_id, name, by_id[line_id].row_version)
                    _done("Item replaced.")
        with remove, st.form("remove_item"):
            line_id = st.selectbox("Line", list(labels), format_func=labels.get, key="remove_line")
            confirm = st.checkbox("Yes, remove this item from the basket")
            if st.form_submit_button("Remove item"):
                with guarded("line_delete"):
                    app.baskets.remove_item(line_id, by_id[line_id].row_version, confirm=confirm)
                    _done("Item removed.")

    with correct, st.form("correct_basket"):
        st.caption(
            "Change the member or the date of this basket. Leave a field as it is to keep it."
        )
        member = st.text_input("Member number", value=str(basket.member_number))
        day = st.date_input("Purchase date", value=basket.purchase_date, format="YYYY-MM-DD")
        if st.form_submit_button("Save changes", type="primary"):
            with guarded("basket_correct"):
                new_member = None if member.strip() == str(basket.member_number) else member
                new_day = None if day == basket.purchase_date else day.isoformat()
                updated = app.baskets.correct_basket(
                    basket.transaction_id, basket.row_version, new_member, new_day
                )
                _done(f"Basket is now {updated.basket_code}.")

    with delete, st.form("delete_basket"):
        st.warning("Deleting a basket removes all of its items. This cannot be undone.")
        confirm = st.checkbox("Yes, delete this basket")
        if st.form_submit_button("Delete basket"):
            with guarded("basket_delete"):
                app.baskets.delete_basket(
                    basket.transaction_id, basket.row_version, confirm=confirm
                )
                st.session_state.pop(_BASKET, None)
                _done(f"Basket {basket.basket_code} deleted.")


# -- create ------------------------------------------------------------------------------


def _create() -> None:
    app = services()
    with st.form("create_basket"):
        st.caption("A member can have one basket per day. New items are created automatically.")
        member = st.text_input("Member number", placeholder="for example 1808")
        day = st.date_input("Purchase date", value=None, format="YYYY-MM-DD")
        names = st.multiselect(
            "Items",
            _item_names(),
            accept_new_options=True,
            placeholder="Choose items or type new ones",
        )
        if st.form_submit_button("Create basket", type="primary", icon=":material/add:"):
            with guarded("basket_create"):
                basket = app.baskets.create_basket(member, day.isoformat() if day else "", names)
                _done(f"Created basket {basket.basket_code}.", basket.transaction_id)


# -- member baskets -------------------------------------------------------------------------


def _member_baskets() -> None:
    app = services()
    with st.form("member_baskets"):
        member = st.text_input("Member number", placeholder="for example 1808")
        submitted = st.form_submit_button("Show baskets", icon=":material/person_search:")
    if submitted:
        with guarded("member_baskets"):
            baskets = app.baskets.member_baskets(member, 500)
            if not baskets:
                st.info("This member has no baskets.")
                return
            table(
                pd.DataFrame(
                    [
                        {
                            "basket id": b.transaction_id,
                            "code": b.basket_code,
                            "date": b.purchase_date.isoformat(),
                            "items": ", ".join(sorted(b.item_names)),
                            "distinct items": b.distinct_items,
                        }
                        for b in baskets
                    ]
                )
            )
            st.caption("Open a basket by entering its id under **Find and edit a basket**.")


# -- items and categories ---------------------------------------------------------------------


def _items_and_categories() -> None:
    app = services()
    categories = [c.category_name for c in app.baskets.categories()]
    chosen = st.selectbox("Show category", ["All categories", *categories])
    items = app.baskets.items(None if chosen == "All categories" else chosen)
    table(
        pd.DataFrame([{"item": i.item_name, "category": i.category_name} for i in items]),
        height=300,
    )
    left, right = st.columns(2)
    with left, st.form("set_category"):
        st.markdown("**Change an item's category**")
        item = st.selectbox("Item", _item_names(), index=None, key="category_item")
        category = st.selectbox("New category", categories)
        if st.form_submit_button("Save category", type="primary"):
            with guarded("item_category"):
                if not item:
                    st.error("Choose an item.")
                else:
                    app.baskets.set_item_category(item, category)
                    _done(f"{item} is now in {category}.")
    with right, st.form("add_alias"):
        st.markdown("**Add an alias**")
        st.caption("Future imports and searches treat the alias as the item, e.g. 'full fat milk'.")
        alias = st.text_input("Alias")
        item = st.selectbox("Means", _item_names(), index=None, key="alias_item")
        if st.form_submit_button("Add alias", type="primary"):
            with guarded("alias_add"):
                if not item:
                    st.error("Choose the item the alias stands for.")
                else:
                    app.baskets.add_alias(alias, item)
                    _done(f"'{alias}' now means {item}.")


# -- erase -------------------------------------------------------------------------------------


def _erase_member() -> None:
    app = services()
    st.markdown(
        "Right to erasure: permanently remove a member and every basket they made. "
        "The audit log keeps only the pseudonym, and deleted data is overwritten on disk."
    )
    with st.form("erase_member"):
        member = st.text_input("Member number")
        again = st.text_input("Type the member number again")
        confirm = st.checkbox("Yes, permanently erase this member")
        if st.form_submit_button("Erase member"):
            with guarded("member_erase"):
                if member.strip() != again.strip():
                    st.error("The two member numbers do not match.")
                else:
                    removed = app.baskets.erase_member(member, confirm=confirm)
                    st.session_state.pop(_BASKET, None)
                    _done(f"Member erased with {removed} basket(s).")
