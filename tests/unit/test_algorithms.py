"""Co-occurrence graph, bounded-heap top-k and BFS (FR-29 to FR-32)."""

import random

import pytest

from basket_analytics.algorithms import (
    CoOccurrenceGraph,
    bfs_neighbourhood,
    shortest_path,
    top_k,
)

BASKETS = [
    ["milk", "bread", "eggs"],
    ["milk", "bread"],
    ["milk", "milk", "beer"],  # repeat counts once
    ["beer", "crisps"],
    ["tea"],
    [],  # empty basket still counts towards the total
]


@pytest.fixture
def graph() -> CoOccurrenceGraph:
    return CoOccurrenceGraph.from_baskets(BASKETS)


# -- graph -----------------------------------------------------------------------------


def test_counts_nodes_edges_and_baskets(graph):
    assert graph.basket_count == 6
    assert graph.nodes() == ["beer", "bread", "crisps", "eggs", "milk", "tea"]
    assert graph.node_count == 6
    # milk-bread, milk-eggs, bread-eggs, milk-beer, beer-crisps
    assert graph.edge_count == 5
    assert sorted(graph.edges()) == [
        ("beer", "crisps", 1),
        ("beer", "milk", 1),
        ("bread", "eggs", 1),
        ("bread", "milk", 2),
        ("eggs", "milk", 1),
    ]


def test_adjacency_is_symmetric(graph):
    for a in graph.nodes():
        for b, weight in graph.neighbours(a).items():
            assert graph.edge_weight(b, a) == weight


def test_repeated_item_in_basket_counts_once(graph):
    assert graph.item_basket_count("milk") == 3
    assert graph.edge_weight("milk", "milk") == 0


def test_single_item_basket_is_a_node_without_edges(graph):
    assert "tea" in graph
    assert graph.degree("tea") == 0 and graph.neighbours("tea") == {}


def test_degree_and_weighted_degree(graph):
    assert graph.degree("milk") == 3
    assert graph.weighted_degree("milk") == 4


def test_unknown_item_is_safe(graph):
    assert "caviar" not in graph
    assert graph.neighbours("caviar") == {}
    assert graph.degree("caviar") == graph.weighted_degree("caviar") == 0
    assert graph.edge_weight("caviar", "milk") == 0


def test_neighbours_returns_a_copy(graph):
    graph.neighbours("milk")["bread"] = 999
    assert graph.edge_weight("milk", "bread") == 2


def test_edge_stats_support_confidence_lift(graph):
    stats = graph.edge_stats("bread", "milk")
    assert stats.together == 2
    assert stats.support == pytest.approx(2 / 6)
    assert stats.confidence == pytest.approx(1.0)  # every bread basket has milk
    assert stats.lift == pytest.approx(1.0 / (3 / 6))


def test_edge_stats_unknown_items_give_zero(graph):
    stats = graph.edge_stats("caviar", "milk")
    assert (stats.together, stats.confidence, stats.lift) == (0, 0.0, 0.0)


def test_empty_graph():
    graph = CoOccurrenceGraph()
    assert (graph.basket_count, graph.node_count, graph.edge_count) == (0, 0, 0)
    assert graph.edge_stats("a", "b").support == 0.0


# -- top-k -------------------------------------------------------------------------------


def _sorted_reference(pairs, k):
    return sorted(pairs, key=lambda p: (-p[1], p[0]))[:k]


@pytest.mark.parametrize("seed", range(20))
def test_top_k_matches_full_sort_with_ties(seed):
    rng = random.Random(seed)
    pairs = [(f"item{i:03d}", rng.randint(0, 10)) for i in range(200)]
    rng.shuffle(pairs)
    for k in (1, 5, 50, 200, 500):
        assert top_k(pairs, k) == _sorted_reference(pairs, k)


def test_top_k_ties_break_by_key_ascending():
    assert top_k([("c", 1), ("a", 1), ("b", 1)], 2) == [("a", 1), ("b", 1)]


def test_top_k_tuple_scores():
    pairs = [("m1", (3, 5)), ("m2", (3, 9)), ("m3", (4, 1))]
    assert top_k(pairs, 2) == [("m3", (4, 1)), ("m2", (3, 9))]


@pytest.mark.parametrize("k", [0, -3])
def test_top_k_non_positive_k_is_empty(k):
    assert top_k([("a", 1)], k) == []


def test_top_k_empty_input_and_generator():
    assert top_k([], 3) == []
    assert top_k(((str(i), i) for i in range(10)), 2) == [("9", 9), ("8", 8)]


@pytest.mark.parametrize("k", [1.5, "3", True, None])
def test_top_k_rejects_non_int_k(k):
    with pytest.raises(TypeError):
        top_k([("a", 1)], k)


# -- BFS ----------------------------------------------------------------------------------

CHAIN = [["a", "b"], ["b", "c"], ["c", "d"], ["a", "b"], ["x", "y"]]


@pytest.fixture
def chain() -> CoOccurrenceGraph:
    return CoOccurrenceGraph.from_baskets(CHAIN)


def test_bfs_hops(chain):
    assert bfs_neighbourhood(chain, "a", 1) == [("b", 1)]
    assert bfs_neighbourhood(chain, "a", 3) == [("b", 1), ("c", 2), ("d", 3)]
    assert bfs_neighbourhood(chain, "a", 10) == [("b", 1), ("c", 2), ("d", 3)]


def test_bfs_zero_hops_and_unknown_start(chain):
    assert bfs_neighbourhood(chain, "a", 0) == []
    assert bfs_neighbourhood(chain, "zzz", 2) == []
    with pytest.raises(ValueError):
        bfs_neighbourhood(chain, "a", -1)


def test_bfs_min_weight_drops_weak_edges(chain):
    assert bfs_neighbourhood(chain, "a", 3, min_weight=2) == [("b", 1)]


def test_bfs_does_not_cross_components(chain):
    assert all(item not in {"x", "y"} for item, _ in bfs_neighbourhood(chain, "a", 10))


def test_shortest_path(chain):
    assert shortest_path(chain, "a", "d") == ["a", "b", "c", "d"]
    assert shortest_path(chain, "d", "a") == ["d", "c", "b", "a"]
    assert shortest_path(chain, "a", "a") == ["a"]
    assert shortest_path(chain, "a", "x") is None
    assert shortest_path(chain, "a", "nope") is None
    assert shortest_path(chain, "a", "d", min_weight=2) is None


def test_shortest_path_is_deterministic_when_two_routes_tie():
    graph = CoOccurrenceGraph.from_baskets([["s", "m2"], ["s", "m1"], ["m1", "t"], ["m2", "t"]])
    assert shortest_path(graph, "s", "t") == ["s", "m1", "t"]
