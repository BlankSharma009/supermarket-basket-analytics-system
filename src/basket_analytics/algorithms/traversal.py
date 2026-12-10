"""Breadth-first search over the co-occurrence graph (FR-31).

BFS visits items in order of hop distance from the start item, so it answers
"which items are within h hops?" and "what is the shortest chain of
co-purchases between two items?". Each node and edge is visited at most once:
O(V + E) time and O(V) space, using ``collections.deque`` for O(1) queue
operations.

``min_weight`` ignores weak edges (pairs seen together fewer times), which
matters here: almost every pair of popular items co-occurs at least once, so
with no threshold nearly everything is one hop away.
"""

from __future__ import annotations

from collections import deque

from basket_analytics.algorithms.co_occurrence_graph import CoOccurrenceGraph


def bfs_neighbourhood(
    graph: CoOccurrenceGraph, start: str, max_hops: int = 1, min_weight: int = 1
) -> list[tuple[str, int]]:
    """Items reachable from ``start`` within ``max_hops``, as (item, hops).

    Sorted by hops, then name. The start item itself is not included. An
    unknown start item gives an empty list.
    """
    if max_hops < 0:
        raise ValueError("max_hops cannot be negative")
    if start not in graph:
        return []
    distance = {start: 0}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if distance[current] == max_hops:
            continue
        for neighbour, weight in graph.neighbours(current).items():
            if weight >= min_weight and neighbour not in distance:
                distance[neighbour] = distance[current] + 1
                queue.append(neighbour)
    found = [(item, hops) for item, hops in distance.items() if item != start]
    return sorted(found, key=lambda pair: (pair[1], pair[0]))


def shortest_path(
    graph: CoOccurrenceGraph, start: str, goal: str, min_weight: int = 1
) -> list[str] | None:
    """Fewest-hop chain of items from ``start`` to ``goal``, or None if unreachable.

    Neighbours are explored in name order, so the result is deterministic.
    """
    if start not in graph or goal not in graph:
        return None
    if start == goal:
        return [start]
    parent: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for neighbour in sorted(graph.neighbours(current)):
            if graph.edge_weight(current, neighbour) < min_weight or neighbour in parent:
                continue
            parent[neighbour] = current
            if neighbour == goal:
                path = [goal]
                while parent[path[-1]] is not None:
                    path.append(parent[path[-1]])  # type: ignore[arg-type]
                return path[::-1]
            queue.append(neighbour)
    return None
