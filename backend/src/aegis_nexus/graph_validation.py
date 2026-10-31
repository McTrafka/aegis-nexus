from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable
from uuid import UUID


@dataclass(frozen=True)
class GraphEdge:
    id: UUID
    provider_id: UUID
    dependent_id: UUID


def validate_dag(edges: Iterable[GraphEdge]) -> dict[str, object]:
    edge_list = list(edges)
    issues: list[dict[str, object]] = []

    self_loops = [edge for edge in edge_list if edge.provider_id == edge.dependent_id]
    for edge in self_loops:
        node = str(edge.provider_id)
        issues.append(
            {
                "code": "graph.self_loop",
                "severity": "error",
                "message": "A dependency cannot reference the same component as provider and dependent",
                "node_ids": [node],
                "dependency_ids": [str(edge.id)],
                "cycle_path": [node, node],
            }
        )

    adjacency: dict[UUID, list[GraphEdge]] = defaultdict(list)
    nodes: set[UUID] = set()
    for edge in edge_list:
        if edge.provider_id == edge.dependent_id:
            continue
        adjacency[edge.provider_id].append(edge)
        nodes.add(edge.provider_id)
        nodes.add(edge.dependent_id)

    for outgoing in adjacency.values():
        outgoing.sort(key=lambda item: (str(item.dependent_id), str(item.id)))

    color: dict[UUID, int] = {node: 0 for node in nodes}
    parent: dict[UUID, UUID] = {}
    parent_edge: dict[UUID, UUID] = {}

    for start in sorted(nodes, key=str):
        if color[start] != 0:
            continue

        color[start] = 1
        stack: list[tuple[UUID, int]] = [(start, 0)]

        while stack:
            node, index = stack[-1]
            outgoing = adjacency.get(node, [])

            if index >= len(outgoing):
                color[node] = 2
                stack.pop()
                continue

            edge = outgoing[index]
            stack[-1] = (node, index + 1)
            target = edge.dependent_id

            if color.get(target, 0) == 0:
                color[target] = 1
                parent[target] = node
                parent_edge[target] = edge.id
                stack.append((target, 0))
                continue

            if color[target] != 1:
                continue

            reverse_nodes = [node]
            reverse_edges: list[UUID] = []
            cursor = node
            while cursor != target:
                reverse_edges.append(parent_edge[cursor])
                cursor = parent[cursor]
                reverse_nodes.append(cursor)

            cycle_nodes = list(reversed(reverse_nodes))
            cycle_edges = list(reversed(reverse_edges)) + [edge.id]
            cycle_path = cycle_nodes + [target]

            issues.append(
                {
                    "code": "graph.cycle_detected",
                    "severity": "error",
                    "message": "Directed dependency cycle detected; MVP models must be acyclic",
                    "node_ids": [str(value) for value in cycle_nodes],
                    "dependency_ids": [str(value) for value in cycle_edges],
                    "cycle_path": [str(value) for value in cycle_path],
                }
            )
            return {"status": "invalid", "issues": issues}

    return {"status": "invalid" if issues else "valid", "issues": issues}
