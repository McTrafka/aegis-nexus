"""AEGIS NEXUS cloud demo — the stored files that database rows refer to (run with python3 -I).

Two kinds of objects live outside PostgreSQL and are referenced by rows:
  * ml_dataset_asset.storage_key -> <quarantine root>/<storage_key>, a regular file whose sha256 and
    byte_size are in the row (external datasets, written by the API before the row is inserted);
  * import_job.stored_object_ref -> <import root>/<stored_object_ref>/, a directory of regular files
    whose package digest (aegis_nexus.import_validation.package_sha256: sorted names, each name NUL
    content) is import_job.content_sha256.
The application never deletes either once the row exists.

    refs.tsv lines:  asset<TAB>storage_key<TAB>sha256<TAB>byte_size
                     import<TAB>stored_object_ref<TAB>content_sha256<TAB>size_bytes

    collect   <refs.tsv> <quarantine root> <import root> <out.tar> <out inventory.json>
    verify    <files.tar> <manifest.json>                 archive == inventory, hashes recomputed
    covers    <refs.tsv> <manifest.json>                  every reference of a database is in the inventory
    unpack    <files.tar> <manifest.json> <quarantine root> <import root> <moved list>
    check     <refs.tsv> <quarantine root> <import root>  every reference resolves on disk, hashes match
    key-check <key file>                                   HMAC-SHA256(key, fixed label): proves the key
                                                           without revealing it

Errors go to stderr as one line and exit 1. Paths and file contents are never printed; keys are
the application's UUIDs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tarfile
from pathlib import Path

KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
NAME_RE = re.compile(r"^[^/\\\0]{1,255}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
KEY_CHECK_LABEL = b"aegis-nexus ml_fingerprint_key check v1"
QUARANTINE, IMPORT = "ml-quarantine", "import"


class Failure(Exception):
    pass


def fail(message: str) -> None:
    raise Failure(message)


def read_refs(path: str) -> list[tuple[str, str, str, int]]:
    refs = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 4 or parts[0] not in ("asset", "import"):
            fail(f"reference line {number}: unexpected format")
        kind, key, digest, size = parts
        if not KEY_RE.match(key) or key in (".", ".."):
            fail(f"reference line {number}: unsafe storage key")
        if not HEX_RE.match(digest.strip()) or not size.isdigit():
            fail(f"reference line {number}: unexpected digest or size")
        refs.append((kind, key, digest.strip(), int(size)))
    keys = [(k, key) for k, key, _, _ in refs]
    if len(set(keys)) != len(keys):
        fail("duplicate storage keys")
    return refs


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def package_files(directory: Path) -> list[Path]:
    """The files of an import directory, exactly as package_sha256 sees them (no symlink, no subdir)."""
    entries = sorted(directory.iterdir(), key=lambda item: item.name)
    for item in entries:
        if item.is_symlink() or not item.is_file():
            fail("an import directory contains something other than regular files")
    return entries


def package_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for item in package_files(directory):
        digest.update(item.name.encode("utf-8"))
        digest.update(b"\0")
        with item.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
    return digest.hexdigest()


def check_object(kind: str, key: str, digest: str, size: int, qroot: Path, iroot: Path) -> str | None:
    """None when the object on disk matches its row, else a short reason."""
    if kind == "asset":
        path = qroot / key
        if path.is_symlink() or not path.is_file():
            return "missing"
        if path.stat().st_size != size:
            return "size differs"
        return None if file_sha256(path) == digest else "sha256 differs"
    path = iroot / key
    if path.is_symlink() or not path.is_dir():
        return "missing"
    try:
        files = package_files(path)
    except Failure:
        return "unexpected entries"
    if sum(item.stat().st_size for item in files) != size:
        return "size differs"
    return None if package_sha256(path) == digest else "sha256 differs"


def problems(refs, qroot: Path, iroot: Path) -> list[str]:
    found = []
    for kind, key, digest, size in refs:
        reason = check_object(kind, key, digest, size, qroot, iroot)
        if reason:
            found.append(f"{'ml_dataset_asset' if kind == 'asset' else 'import_job'} {key}: {reason}")
    return found


def report(found: list[str], what: str) -> None:
    if found:
        shown = "; ".join(found[:5]) + (f"; and {len(found) - 5} more" if len(found) > 5 else "")
        fail(f"{len(found)} {what}: {shown}")


# ---------------------------------------------------------------------------------------- collect
def add(tar: tarfile.TarFile, source: Path, name: str) -> None:
    info = tar.gettarinfo(str(source), arcname=name)
    info.uname = info.gname = ""
    if info.isreg():
        with source.open("rb") as stream:
            tar.addfile(info, stream)
    elif info.isdir():
        tar.addfile(info)
    else:
        fail("only regular files and directories can be backed up")


def collect(refs_path: str, qroot: str, iroot: str, out_tar: str, out_inventory: str) -> None:
    refs = read_refs(refs_path)
    q, i = Path(qroot), Path(iroot)
    report(problems(refs, q, i), "database rows refer to missing or changed files (no backup made)")
    inventory = {"ml_quarantine": [], "import": []}
    with tarfile.open(out_tar, "w", format=tarfile.PAX_FORMAT) as tar:
        for kind, key, digest, size in sorted(refs):
            if kind == "asset":
                add(tar, q / key, f"{QUARANTINE}/{key}")
                inventory["ml_quarantine"].append({"key": key, "sha256": digest, "bytes": size})
            else:
                add(tar, i / key, f"{IMPORT}/{key}")
                names = []
                for item in package_files(i / key):
                    add(tar, item, f"{IMPORT}/{key}/{item.name}")
                    names.append(item.name)
                inventory["import"].append({"key": key, "content_sha256": digest, "bytes": size, "files": len(names)})
    Path(out_inventory).write_text(json.dumps(inventory, sort_keys=True), encoding="utf-8")
    print(f"{len(inventory['ml_quarantine'])} quarantined dataset file(s), {len(inventory['import'])} import package(s)")


# ---------------------------------------------------------------------------------------- verify
def inventory_of(manifest_path: str) -> dict:
    storage = json.loads(Path(manifest_path).read_text(encoding="utf-8"))["storage"]
    for entry in storage["ml_quarantine"] + storage["import"]:
        if not KEY_RE.match(entry["key"]) or not HEX_RE.match(entry.get("sha256", entry.get("content_sha256", ""))):
            fail("manifest storage inventory: unexpected entry")
    return storage


def members(tar: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    found = {}
    for member in tar.getmembers():
        name = member.name
        parts = name.split("/")
        if name.startswith("/") or ".." in parts or "" in parts or len(parts) not in (2, 3):
            fail("files.tar: unsafe member name")
        if parts[0] not in (QUARANTINE, IMPORT) or not KEY_RE.match(parts[1]):
            fail("files.tar: unexpected member")
        if len(parts) == 3 and (parts[0] != IMPORT or not NAME_RE.match(parts[2])):
            fail("files.tar: unexpected member")
        if not (member.isreg() or (member.isdir() and parts[0] == IMPORT and len(parts) == 2)):
            fail("files.tar: only regular files and import directories are allowed")
        if name in found:
            fail("files.tar: duplicate member")
        found[name] = member
    return found


def stream_into(tar: tarfile.TarFile, member: tarfile.TarInfo, digest) -> int:
    total = 0
    with tar.extractfile(member) as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
            total += len(chunk)
    return total


def verify_archive(tar_path: str, manifest_path: str) -> dict[str, tarfile.TarInfo]:
    storage = inventory_of(manifest_path)
    with tarfile.open(tar_path, "r:") as tar:
        found = members(tar)
        expected_dirs = {f"{IMPORT}/{e['key']}" for e in storage["import"]}
        expected_assets = {f"{QUARANTINE}/{e['key']}": e for e in storage["ml_quarantine"]}
        got_assets = {n for n in found if n.startswith(QUARANTINE + "/")}
        got_dirs = {n for n, m in found.items() if m.isdir()}
        if got_assets != set(expected_assets) or got_dirs != expected_dirs:
            fail("files.tar does not contain exactly the objects of the manifest inventory")
        for name, entry in expected_assets.items():
            digest = hashlib.sha256()
            total = stream_into(tar, found[name], digest)
            if total != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
                fail(f"files.tar: ml_dataset_asset {entry['key']} differs from the inventory")
        for entry in storage["import"]:
            prefix = f"{IMPORT}/{entry['key']}/"
            names = sorted(n for n in found if n.startswith(prefix))
            if len(names) != entry["files"]:
                fail(f"files.tar: import_job {entry['key']} has a different number of files")
            digest, total = hashlib.sha256(), 0
            for name in names:  # same order as package_sha256: sorted by file name
                digest.update(name[len(prefix):].encode("utf-8"))
                digest.update(b"\0")
                total += stream_into(tar, found[name], digest)
            if total != entry["bytes"] or digest.hexdigest() != entry["content_sha256"]:
                fail(f"files.tar: import_job {entry['key']} differs from the inventory")
    return found


def covers(refs_path: str, manifest_path: str) -> None:
    storage = inventory_of(manifest_path)
    have = {("asset", e["key"], e["sha256"]) for e in storage["ml_quarantine"]}
    have |= {("import", e["key"], e["content_sha256"]) for e in storage["import"]}
    missing = [f"{'ml_dataset_asset' if k == 'asset' else 'import_job'} {key}"
               for k, key, digest, _ in read_refs(refs_path) if (k, key, digest) not in have]
    report(missing, "database rows refer to files that are not in the backup")


# ---------------------------------------------------------------------------------------- unpack
def unpack(tar_path: str, manifest_path: str, qroot: str, iroot: str, moved_list: str) -> None:
    """Stage inside each root (same file system), verify, then rename each object into place.
    Every object renamed into place is appended to moved_list first, for the caller's rollback."""
    found = verify_archive(tar_path, manifest_path)
    roots = {QUARANTINE: Path(qroot), IMPORT: Path(iroot)}
    for root in roots.values():
        if root.is_symlink() or not root.is_dir():
            fail("a storage root is missing or a symbolic link")
    staging = {}
    try:
        for kind, root in roots.items():
            staging[kind] = root / f".restore-{secrets.token_hex(8)}"
            staging[kind].mkdir(mode=0o700)
        with tarfile.open(tar_path, "r:") as tar:
            for name in sorted(found):  # directories before their files
                member = found[name]
                kind, rest = name.split("/", 1)
                target = staging[kind] / rest
                if member.isdir():
                    target.mkdir(mode=0o700)
                else:
                    with tar.extractfile(member) as source, open(target, "xb") as output:
                        shutil.copyfileobj(source, output)
                        output.flush()
                        os.fsync(output.fileno())
                os.chown(target, member.uid, member.gid)
                os.chmod(target, stat.S_IMODE(member.mode))
        storage = inventory_of(manifest_path)
        refs = [("asset", e["key"], e["sha256"], e["bytes"]) for e in storage["ml_quarantine"]]
        refs += [("import", e["key"], e["content_sha256"], e["bytes"]) for e in storage["import"]]
        report(problems(refs, staging[QUARANTINE], staging[IMPORT]), "staged objects differ from the inventory")
        with open(moved_list, "a", encoding="utf-8") as moved:
            for kind, key, _, _ in refs:
                area = QUARANTINE if kind == "asset" else IMPORT
                final = roots[area] / key
                if os.path.lexists(final):
                    fail(f"{area}/{key} already exists on the stand")
                moved.write(f"{area}\t{key}\n")
                moved.flush()
                os.rename(staging[area] / key, final)
    finally:
        for path in staging.values():
            if path.exists() and not path.is_symlink():
                shutil.rmtree(path)
    print(f"{len(found)} archive member(s) restored")


def check(refs_path: str, qroot: str, iroot: str) -> None:
    refs = read_refs(refs_path)
    report(problems(refs, Path(qroot), Path(iroot)), "database rows refer to missing or changed files")
    print(f"{sum(1 for r in refs if r[0] == 'asset')} dataset file(s) and {sum(1 for r in refs if r[0] == 'import')} import package(s) present with matching sha256")


def key_check(path: str) -> None:
    key = Path(path).read_text(encoding="utf-8").strip()
    if not HEX_RE.match(key):
        fail("the key file has an unexpected format")
    print(hmac.new(key.encode("ascii"), KEY_CHECK_LABEL, hashlib.sha256).hexdigest())


def main(argv: list[str]) -> int:
    commands = {"collect": (collect, 5), "verify": (verify_archive, 2), "covers": (covers, 2),
                "unpack": (unpack, 5), "check": (check, 3), "key-check": (key_check, 1)}
    if len(argv) < 2 or argv[1] not in commands or len(argv) - 2 != commands[argv[1]][1]:
        sys.stderr.write("usage: backup_files.py " + "|".join(commands) + " ...\n")
        return 2
    try:
        commands[argv[1]][0](*argv[2:])
    except Failure as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    except (OSError, ValueError, KeyError, tarfile.TarError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"{type(exc).__name__}: storage files could not be processed\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
