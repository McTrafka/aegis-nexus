import asyncio
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi import UploadFile

from aegis_nexus.external_dataset_storage import (
    AssetUploadError,
    safe_filename,
    stage_upload,
)


def upload(name: str, content: bytes, media_type: str | None = None) -> UploadFile:
    return UploadFile(
        filename=name,
        file=BytesIO(content),
        headers={"content-type": media_type} if media_type else None,
    )


def stage(item: UploadFile, root: Path, *, max_bytes: int = 1024 * 1024):
    asset_id = uuid4()
    result = asyncio.run(
        stage_upload(item, root=root, asset_id=asset_id, max_bytes=max_bytes)
    )
    return asset_id, result


@pytest.mark.parametrize(
    "filename",
    ["../dataset.csv", "folder/dataset.csv", "folder\\dataset.csv", "dataset.exe"],
)
def test_unsafe_or_unsupported_filename_is_rejected(filename: str) -> None:
    with pytest.raises(AssetUploadError):
        safe_filename(filename)


def test_csv_is_streamed_to_opaque_quarantine_key(tmp_path: Path) -> None:
    asset_id, result = stage(
        upload("training.csv", b"feature,target\n1,2\n"),
        tmp_path,
    )
    stored = tmp_path / str(asset_id)
    assert stored.read_bytes() == b"feature,target\n1,2\n"
    if os.name == "posix":
        assert stored.stat().st_mode & 0o777 == 0o600
    assert result.storage_key == str(asset_id)
    assert result.asset_format == "csv"
    assert result.detected_media_type == "text/csv"
    assert len(result.content_sha256) == 64
    assert not list(tmp_path.glob(".upload-*"))


@pytest.mark.parametrize(
    "content",
    [
        b"feature,target\n1,2\n",
        b"\xef\xbb\xbffeature,target\n1,2\n",
        "система,оценка\nплатёж,0.75\n".encode("utf-8"),
    ],
)
def test_utf8_csv_is_quarantined_as_original_bytes_with_original_checksum(
    tmp_path: Path, content: bytes
) -> None:
    asset_id, result = stage(upload("research.csv", content), tmp_path)
    stored = tmp_path / str(asset_id)
    assert stored.read_bytes() == content
    assert result.byte_size == len(content)
    assert result.content_sha256 == sha256(content).hexdigest()


@pytest.mark.parametrize(
    "content",
    [
        b"\xff\xfeinvalid\n",
        "система,оценка\nплатёж,0.75\n".encode("cp1251"),
    ],
)
def test_non_utf8_csv_is_rejected_without_leaving_user_bytes(tmp_path: Path, content: bytes) -> None:
    with pytest.raises(AssetUploadError) as error:
        stage(upload("non-utf8.csv", content), tmp_path)
    assert error.value.code == "ml.dataset.encoding_invalid"
    assert "платёж" not in error.value.detail
    assert not list(tmp_path.iterdir())


def test_empty_csv_is_rejected_without_leaving_user_bytes(tmp_path: Path) -> None:
    with pytest.raises(AssetUploadError) as error:
        stage(upload("empty.csv", b""), tmp_path)
    assert error.value.code == "ml.dataset.empty"
    assert not list(tmp_path.iterdir())


def test_size_limit_removes_partial_upload(tmp_path: Path) -> None:
    with pytest.raises(AssetUploadError) as error:
        stage(upload("large.csv", b"x" * 20), tmp_path, max_bytes=10)
    assert error.value.code == "ml.dataset.too_large"
    assert not list(tmp_path.iterdir())


def test_parquet_requires_both_signatures(tmp_path: Path) -> None:
    with pytest.raises(AssetUploadError) as error:
        stage(upload("training.parquet", b"PAR1invalid"), tmp_path)
    assert error.value.code == "ml.dataset.content_invalid"
    assert not list(tmp_path.iterdir())


def _xlsx_bytes(path: Path, *, macro: bool = False) -> bytes:
    with ZipFile(path, "w") as workbook:
        workbook.writestr("[Content_Types].xml", "<Types/>")
        workbook.writestr("xl/workbook.xml", "<workbook/>")
        workbook.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
        if macro:
            workbook.writestr("xl/vbaProject.bin", b"macro")
    return path.read_bytes()


def test_controlled_xlsx_is_accepted(tmp_path: Path) -> None:
    source = tmp_path / "source.zip"
    content = _xlsx_bytes(source)
    source.unlink()
    asset_id, result = stage(upload("training.xlsx", content), tmp_path)
    assert result.asset_format == "xlsx"
    assert (tmp_path / str(asset_id)).exists()


def test_macro_enabled_xlsx_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source.zip"
    content = _xlsx_bytes(source, macro=True)
    source.unlink()
    with pytest.raises(AssetUploadError) as error:
        stage(upload("training.xlsx", content), tmp_path)
    assert error.value.code == "ml.dataset.xlsx_unsafe"
    assert not list(tmp_path.iterdir())


# --- V14.6a.2: UTF-8 validation must not depend on chunk or prefix boundaries ---

from aegis_nexus import external_dataset_storage as storage_module  # noqa: E402

LEGACY_PREFIX = 8192  # size of the former fixed prefix that caused the incident
MULTIBYTE = {2: "й", 3: "€", 4: "𝔄"}


def crossing(char: str, start: int, boundary: int = LEGACY_PREFIX, *, bom: bool = False) -> bytes:
    """Valid UTF-8 CSV whose multi-byte ``char`` starts at ``start`` and crosses ``boundary``."""
    encoded = char.encode("utf-8")
    assert start < boundary < start + len(encoded)
    head = (b"\xef\xbb\xbf" if bom else b"") + "колонка,значение\n".encode("utf-8")
    body = head + b"x" * (start - len(head)) + encoded + ",1\n" .encode() + "строка,2\n".encode("utf-8") * 50
    assert body[start:start + len(encoded)] == encoded
    body.decode("utf-8-sig")
    return body


def stage_error(content: bytes, root: Path, name: str = "research.csv") -> AssetUploadError:
    with pytest.raises(AssetUploadError) as error:
        stage(upload(name, content), root, max_bytes=8 * 1024 * 1024)
    assert not [path for path in root.iterdir()], "no user bytes may remain in quarantine"
    return error.value


@pytest.mark.parametrize(
    ("width", "offset"),
    [(2, 1), (3, 1), (3, 2), (4, 1), (4, 2), (4, 3)],
)
def test_valid_multibyte_character_crossing_the_8192_boundary_is_accepted(
    tmp_path: Path, width: int, offset: int
) -> None:
    content = crossing(MULTIBYTE[width], LEGACY_PREFIX - offset)
    asset_id, result = stage(upload("research.csv", content), tmp_path, max_bytes=8 * 1024 * 1024)
    assert (tmp_path / str(asset_id)).read_bytes() == content
    assert result.content_sha256 == sha256(content).hexdigest()
    assert result.byte_size == len(content)


def test_boundary_crossing_with_utf8_bom_is_accepted(tmp_path: Path) -> None:
    content = crossing("й", LEGACY_PREFIX - 1, bom=True)
    asset_id, result = stage(upload("research.csv", content), tmp_path)
    assert (tmp_path / str(asset_id)).read_bytes() == content
    assert result.content_sha256 == sha256(content).hexdigest()


@pytest.mark.parametrize("width", [2, 3, 4])
def test_character_crossing_the_internal_stream_chunk_boundary_is_accepted(
    tmp_path: Path, width: int
) -> None:
    chunk = storage_module._TEXT_VALIDATION_CHUNK
    content = crossing(MULTIBYTE[width], chunk - 1, boundary=chunk)
    asset_id, result = stage(upload("research.csv", content), tmp_path)
    assert result.content_sha256 == sha256(content).hexdigest()


@pytest.mark.parametrize("chunk", [1, 2, 3, 5, 7, 4096])
def test_every_chunk_size_accepts_valid_multibyte_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    monkeypatch.setattr(storage_module, "_TEXT_VALIDATION_CHUNK", chunk)
    content = "﻿показатель,€,𝔄\r\nзначение,1,2\r\n".encode("utf-8")
    asset_id, _ = stage(upload("research.csv", content), tmp_path)
    assert (tmp_path / str(asset_id)).read_bytes() == content


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda valid: b"\xff" + valid,                                          # at the start
        lambda valid: valid[:LEGACY_PREFIX + 100] + b"\xc3\x28" + valid[LEGACY_PREFIX + 100:],  # after 8192
        lambda valid: valid + b"\xd0",                                           # truncated at the end
        lambda valid: valid + b"\xe2\x82",                                       # truncated 3-byte at the end
        lambda valid: valid[:LEGACY_PREFIX + 10] + b"\xed\xa0\x80" + valid[LEGACY_PREFIX + 10:],  # surrogate
        lambda valid: valid[:200] + b"\xc0\xaf" + valid[200:],                    # overlong encoding
        lambda valid: valid + "конец\n".encode("cp1251"),                         # CP1251 tail
    ],
)
def test_really_invalid_utf8_is_rejected_anywhere(tmp_path: Path, corrupt) -> None:
    # Clean around offset 8192, so only the injected bytes can be invalid.
    valid = ("колонка,значение\n" + "x,1\n" * 4000 + "итог,2\n").encode("utf-8")
    assert valid[:LEGACY_PREFIX].decode("utf-8-sig")
    error = stage_error(corrupt(valid), tmp_path)
    assert error.status == 422 and error.code == "ml.dataset.encoding_invalid"


def test_nul_after_the_first_8192_bytes_is_rejected(tmp_path: Path) -> None:
    valid = crossing("й", LEGACY_PREFIX - 1)
    content = valid[:LEGACY_PREFIX + 50] + b"\x00" + valid[LEGACY_PREFIX + 50:]
    error = stage_error(content, tmp_path)
    assert error.status == 422 and error.code == "ml.dataset.content_invalid"


def test_nul_at_the_very_end_is_rejected(tmp_path: Path) -> None:
    error = stage_error(b"a,b\n1,2\n" * 5000 + b"\x00", tmp_path)
    assert error.code == "ml.dataset.content_invalid"


@pytest.mark.parametrize(
    ("name", "content", "accepted"),
    [
        ("data.json", b"\xef\xbb\xbf" + b" " * 20 + b'[{"a": "\xd0\xb9"}]', True),
        ("data.json", b"\n\t " * 10 + b'{"a": 1}', True),
        ("data.json", b"   \"text\"", False),
        ("data.ndjson", b"  " * 10 + b'{"a": 1}\n{"a": 2}\n', True),
        ("data.ndjson", b"  [1]\n", False),
        ("data.json", b"     ", False),
    ],
)
def test_json_first_significant_character_is_still_checked_across_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, content: bytes, accepted: bool
) -> None:
    monkeypatch.setattr(storage_module, "_TEXT_VALIDATION_CHUNK", 3)
    if accepted:
        stage(upload(name, content), tmp_path)
    else:
        assert stage_error(content, tmp_path, name).code == "ml.dataset.content_invalid"


def test_validation_streams_in_bounded_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole file is checked, but never read into memory at once."""
    reads: list[int] = []
    original_open = Path.open

    class Spy:
        def __init__(self, handle):
            self.handle = handle

        def read(self, size=-1):
            reads.append(size)
            return self.handle.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

    def spy_open(self, mode="r", *args, **kwargs):
        handle = original_open(self, mode, *args, **kwargs)
        return Spy(handle) if mode == "rb" else handle

    monkeypatch.setattr(Path, "open", spy_open)
    content = crossing("й", LEGACY_PREFIX - 1) * 40  # ~1 MiB of valid text
    stage(upload("research.csv", content), tmp_path, max_bytes=8 * 1024 * 1024)
    assert reads and all(0 < size <= storage_module._TEXT_VALIDATION_CHUNK for size in reads)
    assert len(reads) >= len(content) // storage_module._TEXT_VALIDATION_CHUNK


# Real incident files: never committed. Run on a machine that has them, e.g.
#   AEGIS_INCIDENT_DATASET_DIR=/root/incident pytest tests/test_external_dataset_storage.py -k incident
INCIDENT_DIR = os.environ.get("AEGIS_INCIDENT_DATASET_DIR")
INCIDENT_FILES = [
    "01_aegis_nexus_scenario_dataset_UTF8.csv",
    "02_aegis_nexus_scenario_dataset_UTF8.csv",
    "03_aegis_nexus_scenario_dataset_UTF8.csv",
]


@pytest.mark.skipif(not INCIDENT_DIR, reason="AEGIS_INCIDENT_DATASET_DIR is not set (real files are not in Git)")
@pytest.mark.parametrize("name", INCIDENT_FILES)
def test_incident_research_files_are_accepted_unchanged(tmp_path: Path, name: str) -> None:
    source = Path(INCIDENT_DIR) / name
    if not source.exists():
        pytest.skip(f"{name} is not present in AEGIS_INCIDENT_DATASET_DIR")
    content = source.read_bytes()
    asset_id, result = stage(upload(name, content, "text/csv"), tmp_path, max_bytes=50 * 1024 * 1024)
    assert result.content_sha256 == sha256(content).hexdigest()
    assert sha256((tmp_path / str(asset_id)).read_bytes()).hexdigest() == sha256(content).hexdigest()
