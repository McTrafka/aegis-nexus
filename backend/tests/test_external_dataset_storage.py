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
