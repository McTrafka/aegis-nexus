from uuid import UUID

from aegis_nexus.graph_validation import GraphEdge, validate_dag


def uid(value: int) -> UUID:
    return UUID(int=value)


def test_acyclic_graph_is_valid() -> None:
    report = validate_dag(
        [
            GraphEdge(uid(101), uid(1), uid(2)),
            GraphEdge(uid(102), uid(2), uid(3)),
            GraphEdge(uid(103), uid(1), uid(3)),
        ]
    )
    assert report == {"status": "valid", "issues": []}


def test_self_loop_is_rejected_with_identifiers() -> None:
    report = validate_dag([GraphEdge(uid(101), uid(1), uid(1))])
    assert report["status"] == "invalid"
    issue = report["issues"][0]
    assert issue["code"] == "graph.self_loop"
    assert issue["node_ids"] == [str(uid(1))]
    assert issue["dependency_ids"] == [str(uid(101))]


def test_cycle_is_rejected_with_path_and_edges() -> None:
    report = validate_dag(
        [
            GraphEdge(uid(101), uid(1), uid(2)),
            GraphEdge(uid(102), uid(2), uid(3)),
            GraphEdge(uid(103), uid(3), uid(1)),
        ]
    )
    assert report["status"] == "invalid"
    issue = report["issues"][0]
    assert issue["code"] == "graph.cycle_detected"
    assert set(issue["node_ids"]) == {str(uid(1)), str(uid(2)), str(uid(3))}
    assert set(issue["dependency_ids"]) == {
        str(uid(101)),
        str(uid(102)),
        str(uid(103)),
    }
    assert issue["cycle_path"][0] == issue["cycle_path"][-1]


def test_two_thousand_node_chain_does_not_use_recursion() -> None:
    edges = [
        GraphEdge(uid(10_000 + index), uid(index), uid(index + 1))
        for index in range(1, 2000)
    ]
    assert validate_dag(edges)["status"] == "valid"
