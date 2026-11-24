"""V14.6 evidence: the three real research CSV datasets pass staging and profiling unchanged.

The real files are never committed. Point AEGIS_INCIDENT_DATASET_DIR at a directory that
holds them (with and without UTF-8 BOM), e.g.

    AEGIS_INCIDENT_DATASET_DIR=/incident pytest tests/test_incident_datasets_evidence.py -rs

Without the variable every test here is skipped (CI does not have the files); the skip is
reported, not hidden, and the V14.6 release evidence must come from a run where it is set.
Files are matched by their numeric prefix (01_/02_/03_) so a rename of the suffix does not
silently skip a dataset. Expected data-row counts come from the documented dataset sizes.
"""
import asyncio
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import UploadFile

from aegis_nexus.external_dataset_profiling import profile_quarantined_file
from aegis_nexus.external_dataset_storage import stage_upload

INCIDENT_DIR = os.environ.get("AEGIS_INCIDENT_DATASET_DIR")
EXPECTED_ROWS = {"01_": 20, "02_": 384, "03_": 144}

pytestmark = pytest.mark.skipif(
    not INCIDENT_DIR, reason="AEGIS_INCIDENT_DATASET_DIR is not set (real files are not in Git)"
)


def _files() -> list[Path]:
    if not INCIDENT_DIR:
        return []
    return sorted(p for p in Path(INCIDENT_DIR).glob("0[123]_*.csv"))


def test_all_three_datasets_are_present() -> None:
    prefixes = {p.name[:3] for p in _files()}
    assert prefixes == set(EXPECTED_ROWS), f"missing dataset prefixes: {set(EXPECTED_ROWS) - prefixes}"


@pytest.mark.parametrize("path", _files() or [Path("none")], ids=lambda p: p.name)
def test_dataset_is_staged_unchanged_and_profiles_with_expected_rows(tmp_path: Path, path: Path) -> None:
    content = path.read_bytes()
    asset_id = uuid4()
    item = UploadFile(filename=path.name, file=BytesIO(content), headers={"content-type": "text/csv"})
    staged = asyncio.run(stage_upload(item, root=tmp_path, asset_id=asset_id, max_bytes=50 * 1024 * 1024))
    assert staged.content_sha256 == sha256(content).hexdigest()
    stored = (tmp_path / str(asset_id)).read_bytes()
    assert stored == content  # BOM and line endings preserved byte-for-byte

    outcome = profile_quarantined_file(tmp_path / str(asset_id), "csv")
    assert outcome.failure_code is None, outcome.failure_code
    assert outcome.status != "failed"
    assert outcome.row_count == EXPECTED_ROWS[path.name[:3]]
    assert (outcome.column_count or 0) > 1
    bom = "﻿"
    assert not any(bom in c.source_name or bom in c.normalized_name for c in outcome.columns), "BOM leaked into a column name"
