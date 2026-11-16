"""Deterministic group split without group overlap (design section 4.3).

Whole groups are ordered by a keyed HMAC token and assigned by the cumulative
share of rows *before* the group: share < train -> train, < train+validation ->
validation, otherwise test. Only counts and a checksum leave this module; group
values and tokens are never returned.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import hashlib
import hmac
from typing import Sequence
from uuid import UUID

from aegis_nexus import canonical
from aegis_nexus.ml_prepare.errors import PrepareFailure

TRAIN, VALIDATION, TEST = 0, 1, 2


@dataclass(frozen=True)
class SplitOutcome:
    part: array  # array('b') of 0/1/2 per row, aligned with the input rows
    rows: tuple[int, int, int]
    groups: tuple[int, int, int]
    overlap: int
    checksum: str


def group_token(key: bytes, organization_id: UUID, mapping_id: UUID, value: str) -> str:
    message = f"{organization_id}\x1f{mapping_id}\x1f{value}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def part_for_share(share_before: float, train: float, validation: float) -> int:
    if share_before < train:
        return TRAIN
    if share_before < validation:
        return VALIDATION
    return TEST


def assign_groups(
    groups: Sequence[str],
    *,
    key: bytes,
    organization_id: UUID,
    mapping_id: UUID,
    train: float,
    validation: float,
) -> SplitOutcome:
    if len(key) < 32:
        raise ValueError("split key must be at least 32 bytes")
    sizes: dict[str, int] = {}
    for value in groups:
        sizes[value] = sizes.get(value, 0) + 1
    tokens = {value: group_token(key, organization_id, mapping_id, value) for value in sizes}
    total = len(groups)
    accumulated = 0
    part_of: dict[str, int] = {}
    for value in sorted(sizes, key=tokens.__getitem__):
        part_of[value] = part_for_share(accumulated / total if total else 0.0, train, validation)
        accumulated += sizes[value]

    part = array("b", (part_of[value] for value in groups))
    rows = [0, 0, 0]
    for index in part:
        rows[index] += 1
    members: list[set[str]] = [set(), set(), set()]
    for value, index in part_of.items():
        members[index].add(value)
    overlap = (
        len(members[0] & members[1]) + len(members[0] & members[2]) + len(members[1] & members[2])
    )
    checksum = canonical.digest(
        canonical.PREP_SPLIT_DOMAIN,
        sorted([tokens[value], part_of[value]] for value in sizes),
    )
    return SplitOutcome(
        part=part,
        rows=(rows[0], rows[1], rows[2]),
        groups=(len(members[0]), len(members[1]), len(members[2])),
        overlap=overlap,
        checksum=checksum,
    )


def check_split(outcome: SplitOutcome, min_rows: tuple[int, int, int]) -> None:
    if outcome.overlap != 0:
        raise PrepareFailure("split.group_overlap")
    if any(count < minimum for count, minimum in zip(outcome.rows, min_rows, strict=True)):
        raise PrepareFailure("split.min_rows")
