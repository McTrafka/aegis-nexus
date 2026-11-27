"""What a simulation result means, by execution mode (OpenAPI 0.18.0-working, issue #81).

The label is derived from ``parameter_set.mode`` when a result is read, like ``publication``:
it describes the method, not the data, so it holds for results stored before 0.18.0 too and the
stored document and its ``result_checksum`` are unchanged. The mathematics of either mode is not
changed here.

* deterministic: one calculation *on the condition that* the scenario's initial failures happened.
  ``initial_failure_probability`` of the seeds is not applied (``simulation_engine.run_deterministic``
  fails every seed); a dependency propagates when weight x propagation_probability reaches the
  propagation threshold. It is not an expected value.
* monte_carlo: every iteration samples the initial failures, dependencies and common causes with
  their probabilities (``monte_carlo.run_monte_carlo``).
"""

from __future__ import annotations

from typing import Any

EXECUTION_SEMANTICS: dict[str, dict[str, str]] = {
    "deterministic": {
        "kind": "conditional_on_initial_failures",
        "description": (
            "One calculation on the condition that the scenario's initial failures happened: "
            "initial_failure_probability is not applied. Not an expected value."
        ),
    },
    "monte_carlo": {
        "kind": "sampled_iterations",
        "description": (
            "Each iteration samples the initial failures, dependencies and common causes with their "
            "probabilities; quantiles, the 95% interval and the zero-impact share describe the iterations."
        ),
    },
}


def execution_semantics(mode: str | None) -> dict[str, Any] | None:
    """The semantics block for a result of ``mode``; None for an unknown mode."""
    semantics = EXECUTION_SEMANTICS.get(mode or "")
    return {"mode": mode, **semantics} if semantics else None
