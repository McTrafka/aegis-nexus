"""Closed list of V14.6b ``prepare`` failure codes (design section 4.5).

Codes carry no data values. Only infrastructure failures are retried; every
policy, checksum, accounting or schema failure is final on the first attempt.
"""

from __future__ import annotations

FAILURE_CODES = frozenset(
    {
        "checksum_drift.mapping",
        "checksum_drift.profile",
        "checksum_drift.policy_snapshot",
        "checksum_drift.asset",
        "checksum_drift.config",
        "policy.blocked",
        "mapping.not_approved",
        "mapping.unsupported",
        "accounting.row_count_mismatch",
        "accounting.sum_mismatch",
        "schema.header_mismatch",
        "schema.type_mismatch",
        "split.group_overlap",
        "split.min_rows",
        "limits.rows_exceeded",
        "limits.timeout",
        "limits.memory",
        "lease_expired",
        "internal_error",
    }
)

RETRYABLE_CODES = frozenset({"lease_expired", "limits.memory", "internal_error"})


class PrepareFailure(Exception):
    """A fail-closed stop of a prepare job with one code from FAILURE_CODES."""

    def __init__(self, code: str) -> None:
        if code not in FAILURE_CODES:
            raise ValueError(f"unknown prepare failure code: {code}")
        super().__init__(code)
        self.code = code
