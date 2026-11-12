from __future__ import annotations

import codecs
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from typing import BinaryIO
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from fastapi import UploadFile


_FORMATS = {
    ".csv": ("csv", "text/csv"),
    ".json": ("json", "application/json"),
    ".ndjson": ("ndjson", "application/x-ndjson"),
    ".parquet": ("parquet", "application/vnd.apache.parquet"),
    ".xlsx": (
        "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
}
_CHUNK_SIZE = 1024 * 1024
# Read size of the streaming text validation. Any value is correct: the incremental
# decoder carries an incomplete multi-byte sequence over to the next chunk.
_TEXT_VALIDATION_CHUNK = 64 * 1024
_XLSX_REQUIRED = {"[Content_Types].xml", "xl/workbook.xml"}
_XLSX_FORBIDDEN_SUFFIXES = ("vbaproject.bin",)
_XLSX_FORBIDDEN_PREFIXES = ("xl/externallinks/",)


class AssetUploadError(ValueError):
    def __init__(self, *, status: int, code: str, title: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail


@dataclass(frozen=True)
class StagedAsset:
    original_filename: str
    storage_key: str
    asset_format: str
    detected_media_type: str
    byte_size: int
    content_sha256: str


def safe_filename(filename: str | None) -> str:
    if not filename or len(filename) > 255:
        raise AssetUploadError(
            status=422,
            code="ml.dataset.filename_invalid",
            title="Invalid dataset filename",
            detail="The uploaded dataset must have a filename of at most 255 characters",
        )
    if (
        Path(filename).name != filename
        or "/" in filename
        or "\\" in filename
        or any(ord(character) < 32 for character in filename)
    ):
        raise AssetUploadError(
            status=422,
            code="ml.dataset.filename_invalid",
            title="Invalid dataset filename",
            detail="Dataset filenames cannot contain paths or control characters",
        )
    if Path(filename).suffix.lower() not in _FORMATS:
        raise AssetUploadError(
            status=415,
            code="ml.dataset.format_unsupported",
            title="Unsupported dataset format",
            detail="Supported formats are CSV, JSON, NDJSON, Parquet and controlled XLSX",
        )
    return filename


def _encoding_invalid() -> AssetUploadError:
    return AssetUploadError(
        status=422,
        code="ml.dataset.encoding_invalid",
        title="Invalid dataset encoding",
        detail="CSV, JSON and NDJSON datasets must use UTF-8",
    )


def _validate_text(path: Path, asset_format: str) -> None:
    """Strict streaming UTF-8 check of the whole text file.

    A fixed-size prefix must not be decoded on its own: a valid multi-byte
    character crossing the prefix boundary would raise a false
    UnicodeDecodeError (incident V14.6a.2). The incremental ``utf-8-sig``
    decoder keeps an incomplete sequence between chunks, strips an optional
    UTF-8 BOM and fails only on really invalid bytes or a truncated final
    sequence. Memory use is bounded by the chunk size.
    """
    decoder = codecs.getincrementaldecoder("utf-8-sig")(errors="strict")
    first = ""
    with path.open("rb") as source:
        while chunk := source.read(_TEXT_VALIDATION_CHUNK):
            if b"\x00" in chunk:
                raise AssetUploadError(
                    status=422,
                    code="ml.dataset.content_invalid",
                    title="Invalid dataset content",
                    detail="Text datasets cannot contain NUL bytes",
                )
            try:
                text = decoder.decode(chunk, final=False)
            except UnicodeDecodeError as exc:
                raise _encoding_invalid() from exc
            if not first:
                first = text.lstrip()[:1]
    try:
        tail = decoder.decode(b"", final=True)
    except UnicodeDecodeError as exc:
        raise _encoding_invalid() from exc
    if not first:
        first = tail.lstrip()[:1]
    if asset_format == "json" and first not in {"{", "["}:
        raise AssetUploadError(
            status=422,
            code="ml.dataset.content_invalid",
            title="Invalid JSON dataset",
            detail="A JSON dataset must start with an object or array",
        )
    if asset_format == "ndjson" and first != "{":
        raise AssetUploadError(
            status=422,
            code="ml.dataset.content_invalid",
            title="Invalid NDJSON dataset",
            detail="An NDJSON dataset must start with a JSON object",
        )


def _validate_parquet(path: Path) -> None:
    with path.open("rb") as source:
        prefix = source.read(4)
        source.seek(-4, os.SEEK_END)
        suffix = source.read(4)
    if prefix != b"PAR1" or suffix != b"PAR1":
        raise AssetUploadError(
            status=422,
            code="ml.dataset.content_invalid",
            title="Invalid Parquet dataset",
            detail="The uploaded file does not have a valid Parquet signature",
        )


def _validate_xlsx(path: Path, max_bytes: int) -> None:
    try:
        with ZipFile(path) as workbook:
            infos = workbook.infolist()
            if len(infos) > 10000:
                raise AssetUploadError(
                    status=422,
                    code="ml.dataset.xlsx_too_complex",
                    title="XLSX workbook is too complex",
                    detail="The workbook contains too many internal files",
                )
            names = {info.filename for info in infos}
            if not _XLSX_REQUIRED.issubset(names):
                raise AssetUploadError(
                    status=422,
                    code="ml.dataset.content_invalid",
                    title="Invalid XLSX dataset",
                    detail="The file is not a supported XLSX workbook",
                )
            total_uncompressed = 0
            for info in infos:
                normalized = info.filename.replace("\\", "/")
                lowered = normalized.lower()
                parts = Path(normalized).parts
                if (
                    info.flag_bits & 0x1
                    or normalized.startswith("/")
                    or ".." in parts
                    or lowered.endswith(_XLSX_FORBIDDEN_SUFFIXES)
                    or lowered.startswith(_XLSX_FORBIDDEN_PREFIXES)
                ):
                    raise AssetUploadError(
                        status=422,
                        code="ml.dataset.xlsx_unsafe",
                        title="Unsafe XLSX dataset",
                        detail="Encrypted, macro-enabled and externally linked workbooks are forbidden",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > max_bytes * 4:
                    raise AssetUploadError(
                        status=413,
                        code="ml.dataset.xlsx_expansion_limit",
                        title="XLSX expansion limit exceeded",
                        detail="The workbook expands beyond the permitted safety limit",
                    )
    except BadZipFile as exc:
        raise AssetUploadError(
            status=422,
            code="ml.dataset.content_invalid",
            title="Invalid XLSX dataset",
            detail="The uploaded file is not a valid XLSX archive",
        ) from exc


def _validate_content(path: Path, asset_format: str, max_bytes: int) -> None:
    if asset_format in {"csv", "json", "ndjson"}:
        _validate_text(path, asset_format)
    elif asset_format == "parquet":
        _validate_parquet(path)
    elif asset_format == "xlsx":
        _validate_xlsx(path, max_bytes)


async def stage_upload(
    upload: UploadFile,
    *,
    root: Path,
    asset_id: UUID,
    max_bytes: int,
) -> StagedAsset:
    filename = safe_filename(upload.filename)
    asset_format, detected_media_type = _FORMATS[Path(filename).suffix.lower()]
    try:
        root.mkdir(mode=0o770, parents=True, exist_ok=True)
        if root.is_symlink():
            raise OSError("quarantine root cannot be a symbolic link")
        resolved_root = root.resolve(strict=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".upload-", dir=resolved_root)
    except OSError as exc:
        raise AssetUploadError(
            status=503,
            code="ml.dataset.storage_unavailable",
            title="Dataset storage unavailable",
            detail="The local dataset quarantine is not writable",
        ) from exc

    temporary = Path(temporary_name)
    final = resolved_root / str(asset_id)
    digest = sha256()
    total = 0
    try:
        os.chmod(temporary, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            while chunk := await upload.read(_CHUNK_SIZE):
                total += len(chunk)
                if total > max_bytes:
                    raise AssetUploadError(
                        status=413,
                        code="ml.dataset.too_large",
                        title="Dataset is too large",
                        detail=f"The maximum external dataset size is {max_bytes} bytes",
                    )
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())

        if total == 0:
            raise AssetUploadError(
                status=422,
                code="ml.dataset.empty",
                title="Empty dataset",
                detail="An empty file cannot be registered as a dataset",
            )
        _validate_content(temporary, asset_format, max_bytes)
        if final.exists():
            raise OSError("asset storage key already exists")
        os.replace(temporary, final)
        return StagedAsset(
            original_filename=filename,
            storage_key=str(asset_id),
            asset_format=asset_format,
            detected_media_type=detected_media_type,
            byte_size=total,
            content_sha256=digest.hexdigest(),
        )
    except AssetUploadError:
        temporary.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        raise
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        raise AssetUploadError(
            status=503,
            code="ml.dataset.storage_unavailable",
            title="Dataset storage unavailable",
            detail="The uploaded dataset could not be stored safely",
        ) from exc
    finally:
        await upload.close()
