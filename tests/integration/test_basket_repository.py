import json
from datetime import date, datetime

import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.exceptions import (
    ConcurrencyError,
    DataIntegrityError,
    DuplicateRecordError,
    NotFoundError,
    ValidationError,
)
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import BasketRepository, SqliteBasketRepository

DAY = date(2015, 7, 21)


def test_implements_the_port(repo):
    assert isinstance(repo, BasketRepository)


def test_create_basket_creates_member_and_reads_back(repo, pseudonymiser):
    basket = repo.create_basket(1808, DAY)
    assert basket.basket_code == "1808_2015-07-21" and basket.is_empty and basket.row_version == 1
    member = repo.get_member(1808)
    assert member.member_key == pseudonymiser.member_key(1808)
    assert repo.get_basket_by_code("1808_2015-07-21") == basket
    assert repo.create_basket(1808, datetime(2015, 7, 22, 9, 30)).purchase_date == date(2015, 7, 22)


def test_duplicate_basket_and_line_are_refused(repo):
    basket = repo.create_basket(1808, DAY)
    with pytest.raises(DuplicateRecordError, match="already has a basket"):
        repo.create_basket(1808, DAY)
    repo.add_line(basket.transaction_id, "whole milk")
    with pytest.raises(DuplicateRecordError, match="already in this basket"):
        repo.add_line(basket.transaction_id, "  WHOLE   milk ")  # same item after normalising


def test_add_lines_creates_items_and_normalises_names(repo):
    basket = repo.create_basket(1808, DAY)
    line = repo.add_line(basket.transaction_id, "  cream   cheese ", quantity=2)
    assert (line.item_name, line.quantity) == ("cream cheese", 2)
    assert repo.get_item("CREAM CHEESE").item_id == line.item_id
    assert [i.item_name for i in repo.list_items()] == ["cream cheese"]
    reloaded = repo.get_basket(basket.transaction_id)
    assert reloaded.total_quantity == 2 and reloaded.row_version == 2  # line add bumps the basket


@pytest.mark.parametrize(
    ("call", "error"),
    [
        (lambda r: r.create_basket(0, DAY), ValidationError),
        (lambda r: r.create_basket(-3, DAY), ValidationError),
        (lambda r: r.create_basket("1808", DAY), ValidationError),
        (lambda r: r.create_basket(True, DAY), ValidationError),
        (lambda r: r.create_basket(1808, "2015-07-21"), ValidationError),
        (lambda r: r.create_basket(1808, date(2999, 1, 1)), ValidationError),
        (lambda r: r.create_basket(1808, date(1990, 1, 1)), ValidationError),
        (lambda r: r.add_line(1, "milk", quantity=0), ValidationError),
        (lambda r: r.add_line(1, "milk", quantity=1000), ValidationError),
        (lambda r: r.add_line(1, "milk", quantity=1.5), ValidationError),
        (lambda r: r.add_line(1, "   "), ValidationError),
        (lambda r: r.add_line(1, "x" * 101), ValidationError),
        (lambda r: r.add_line(1, "bad\x00name"), ValidationError),
        (lambda r: r.add_line(1, None), ValidationError),
        (lambda r: r.add_line(999, "milk"), NotFoundError),
        (lambda r: r.get_basket(999), NotFoundError),
        (lambda r: r.get_basket(-1), ValidationError),
        (lambda r: r.get_basket_by_code("nope"), NotFoundError),
        (lambda r: r.get_member(4242), NotFoundError),
        (lambda r: r.get_item("unicorn"), NotFoundError),
        (lambda r: r.delete_basket(999), NotFoundError),
        (lambda r: r.delete_line(999), NotFoundError),
        (lambda r: r.update_line_quantity(999, 2, 1), NotFoundError),
        (lambda r: r.list_baskets(1808, limit=0), ValidationError),
        (lambda r: r.list_baskets(1808, offset=-1), ValidationError),
    ],
)
def test_invalid_input_and_missing_records(repo, call, error):
    repo.create_basket(1808, DAY)
    with pytest.raises(error):
        call(repo)


def test_failed_write_leaves_nothing_behind(repo, db):
    with pytest.raises(NotFoundError):
        repo.add_line(999, "brand new item")
    assert db.connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0


def test_unknown_member_lists_no_baskets(repo):
    assert repo.list_baskets(4242) == []


def test_list_baskets_newest_first_with_paging(repo):
    for day in (1, 3, 2):
        repo.create_basket(1808, date(2015, 1, day))
    codes = [b.basket_code for b in repo.list_baskets(1808)]
    assert codes == ["1808_2015-01-03", "1808_2015-01-02", "1808_2015-01-01"]
    assert [b.basket_code for b in repo.list_baskets(1808, limit=1, offset=1)] == [
        "1808_2015-01-02"
    ]


def test_update_quantity_and_replace_item(repo):
    basket = repo.create_basket(1808, DAY)
    line = repo.add_line(basket.transaction_id, "milk")
    line = repo.update_line_quantity(line.basket_item_id, 4, line.row_version)
    assert (line.quantity, line.row_version) == (4, 2)
    line = repo.replace_line_item(line.basket_item_id, "oat milk", line.row_version)
    assert (line.item_name, line.quantity) == ("oat milk", 4)
    repo.add_line(basket.transaction_id, "bread")
    with pytest.raises(DuplicateRecordError):
        repo.replace_line_item(line.basket_item_id, "bread", line.row_version)


def test_update_basket_moves_date_and_member_and_keeps_code_consistent(repo):
    basket = repo.create_basket(1808, DAY)
    moved = repo.update_basket(
        basket.transaction_id, basket.row_version, purchase_date=date(2015, 7, 22)
    )
    assert moved.basket_code == "1808_2015-07-22"
    moved = repo.update_basket(moved.transaction_id, moved.row_version, member_number=2552)
    assert (moved.member_number, moved.basket_code) == (2552, "2552_2015-07-22")
    repo.create_basket(2552, DAY)
    with pytest.raises(DuplicateRecordError):
        repo.update_basket(moved.transaction_id, moved.row_version, purchase_date=DAY)


def test_stale_version_raises_concurrency_error(repo):
    basket = repo.create_basket(1808, DAY)
    line = repo.add_line(basket.transaction_id, "milk")
    repo.update_line_quantity(line.basket_item_id, 2, line.row_version)  # someone else's edit
    with pytest.raises(ConcurrencyError, match="Someone else changed"):
        repo.update_line_quantity(line.basket_item_id, 3, line.row_version)
    with pytest.raises(ConcurrencyError):
        repo.delete_line(line.basket_item_id, expected_version=line.row_version)
    # basket header edit after lines changed
    with pytest.raises(ConcurrencyError):
        repo.update_basket(
            basket.transaction_id, basket.row_version, purchase_date=date(2015, 7, 23)
        )
    assert repo.get_line(line.basket_item_id).quantity == 2


def test_two_users_on_separate_connections(tmp_path, pseudonymiser):
    path = tmp_path / "shared.db"
    alice_db, bob_db = DatabaseManager(path), DatabaseManager(path)
    alice_db.create_schema()
    alice, bob = (
        SqliteBasketRepository(alice_db, pseudonymiser),
        SqliteBasketRepository(bob_db, pseudonymiser),
    )
    basket = alice.create_basket(1808, DAY)
    line = alice.add_line(basket.transaction_id, "milk")
    seen_by_bob = bob.get_line(line.basket_item_id)
    alice.update_line_quantity(line.basket_item_id, 5, line.row_version)
    with pytest.raises(ConcurrencyError):
        bob.update_line_quantity(seen_by_bob.basket_item_id, 9, seen_by_bob.row_version)
    bob.delete_basket(basket.transaction_id)
    with pytest.raises(NotFoundError, match="no longer exists"):
        alice.update_line_quantity(line.basket_item_id, 6, 2)
    alice_db.close(), bob_db.close()


def test_delete_line_and_basket_cascade(repo, db):
    basket = repo.create_basket(1808, DAY)
    first = repo.add_line(basket.transaction_id, "milk")
    repo.add_line(basket.transaction_id, "bread")
    repo.delete_line(first.basket_item_id)
    assert repo.get_basket(basket.transaction_id).item_names == {"bread"}
    assert repo.delete_basket(basket.transaction_id) == 1
    assert db.connection.execute("SELECT COUNT(*) FROM basket_items").fetchone()[0] == 0
    with pytest.raises(NotFoundError):
        repo.get_basket(basket.transaction_id)


def test_delete_basket_with_stale_version(repo):
    basket = repo.create_basket(1808, DAY)
    repo.add_line(basket.transaction_id, "milk")
    with pytest.raises(ConcurrencyError):
        repo.delete_basket(basket.transaction_id, expected_version=basket.row_version)


def test_rename_item_and_name_clash(repo):
    milk = repo.get_or_create_item("milk")
    repo.get_or_create_item("bread")
    renamed = repo.rename_item(milk.item_id, "Whole Milk", milk.row_version)
    assert renamed.item_name == "Whole Milk"
    with pytest.raises(DuplicateRecordError):
        repo.rename_item(renamed.item_id, "BREAD", renamed.row_version)
    with pytest.raises(ConcurrencyError):
        repo.rename_item(renamed.item_id, "milk", milk.row_version)


def test_item_in_use_cannot_be_deleted_directly(repo, db):
    basket = repo.create_basket(1808, DAY)
    repo.add_line(basket.transaction_id, "milk")
    with pytest.raises(DataIntegrityError), db.transaction() as conn:
        conn.execute("DELETE FROM items")


def test_sql_injection_text_is_stored_as_plain_data(repo, db):
    evil = "milk'); DROP TABLE items; --"
    basket = repo.create_basket(1808, DAY)
    line = repo.add_line(basket.transaction_id, evil)
    assert line.item_name == evil
    assert repo.get_item(evil).item_name == evil
    assert db.connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    with pytest.raises(NotFoundError):
        repo.get_basket_by_code("1' OR '1'='1")


def test_erase_member_removes_everything_and_audit_holds_no_number(repo, db):
    for day in (1, 2):
        basket = repo.create_basket(1808, date(2015, 1, day))
        repo.add_line(basket.transaction_id, "milk")
    other = repo.create_basket(2552, DAY)
    assert repo.erase_member(1808) == 2
    with pytest.raises(NotFoundError):
        repo.get_member(1808)
    assert repo.list_baskets(1808) == []
    assert repo.get_basket(other.transaction_id).member_number == 2552
    details = [json.loads(r[0]) for r in db.connection.execute("SELECT details FROM audit_log")]
    assert "1808" not in json.dumps(details)
    with pytest.raises(NotFoundError):
        repo.erase_member(1808)


def test_different_pseudonym_key_is_refused(repo, db):
    repo.create_basket(1808, DAY)
    other = SqliteBasketRepository(db, Pseudonymiser(b"another-key-another-key"))
    with pytest.raises(DataIntegrityError, match="different pseudonym key"):
        other.create_basket(9999, DAY)


def test_basket_item_sets_and_data_version(repo):
    assert list(repo.basket_item_sets()) == []
    v0 = repo.data_version()
    a = repo.create_basket(1, DAY)
    repo.add_line(a.transaction_id, "milk")
    repo.add_line(a.transaction_id, "bread")
    b = repo.create_basket(2, DAY)
    repo.add_line(b.transaction_id, "milk")
    repo.create_basket(3, DAY)  # empty basket is skipped
    assert list(repo.basket_item_sets()) == [frozenset({"milk", "bread"}), frozenset({"milk"})]
    v1 = repo.data_version()
    line = repo.get_basket(b.transaction_id).lines[0]
    repo.update_line_quantity(line.basket_item_id, 2, line.row_version)
    assert v0 != v1 != repo.data_version()


# -- categories and aliases ------------------------------------------------------


def test_new_items_get_their_mapped_category(repo):
    assert repo.get_or_create_item("Whole Milk").category_name == "Dairy and eggs"
    assert repo.get_or_create_item("dragon fruit").category_name == "Uncategorised"
    assert len(repo.list_categories()) == 18
    assert [i.item_name for i in repo.list_items("dairy and eggs")] == ["Whole Milk"]
    assert repo.list_items("Pet care") == []


def test_set_item_category_with_locking(repo):
    item = repo.get_or_create_item("dragon fruit")
    moved = repo.set_item_category(item.item_id, "Fruit and vegetables", item.row_version)
    assert moved.category_name == "Fruit and vegetables" and moved.row_version == 2
    with pytest.raises(ConcurrencyError):
        repo.set_item_category(item.item_id, "Fish", item.row_version)
    with pytest.raises(NotFoundError, match="category"):
        repo.set_item_category(item.item_id, "Toys", moved.row_version)
    with pytest.raises(ValidationError):
        repo.set_item_category(item.item_id, "  ", moved.row_version)


def test_aliases_resolve_to_the_existing_item(repo, db):
    yogurt = repo.get_or_create_item("yogurt")
    repo.add_alias("Yoghurt", "yogurt")
    assert repo.get_item("YOGHURT").item_id == yogurt.item_id
    assert repo.get_or_create_item("yoghurt").item_id == yogurt.item_id
    basket = repo.create_basket(1808, DAY)
    line = repo.add_line(basket.transaction_id, "yoghurt")
    assert line.item_name == "yogurt"
    with pytest.raises(DuplicateRecordError):
        repo.add_line(basket.transaction_id, "yogurt")  # same item under its real name
    assert db.connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    assert repo.list_aliases("yogurt") == ["Yoghurt"]


def test_alias_edge_cases(repo):
    repo.get_or_create_item("yogurt")
    repo.get_or_create_item("whole milk")
    with pytest.raises(DuplicateRecordError, match="already the name of an item"):
        repo.add_alias("Whole Milk", "yogurt")
    with pytest.raises(NotFoundError):
        repo.add_alias("moo juice", "unicorn milk")
    repo.add_alias("yoghurt", "yogurt")
    with pytest.raises(DuplicateRecordError):
        repo.add_alias("YOGHURT", "whole milk")
    with pytest.raises(DuplicateRecordError, match="alias of another item"):
        item = repo.get_item("whole milk")
        repo.rename_item(item.item_id, "yoghurt", item.row_version)
    repo.remove_alias("yoghurt")
    with pytest.raises(NotFoundError):
        repo.remove_alias("yoghurt")


def test_manual_baskets_are_marked_manual(repo):
    assert repo.create_basket(1808, DAY).entry_source == "manual"
