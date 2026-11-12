#!/usr/bin/env python3
"""V14.6a.2 incident probe: ml.dataset.encoding_invalid (INVESTIGATION ONLY).

Standard library only. Prints byte-level facts and HTTP metadata, never row
content: no cell values, no header names, no decoded text. The only bytes shown
are the first four bytes of each file in hex (BOM detection), as requested.

    inspect FILE...           offline facts for each file (items 1-6 + boundary check)
    upload  FILE... [--validate]
                              upload each unmodified file through the API (item 7-12);
                              --validate also starts a validation/profiling job

Environment for ``upload``: AEGIS_PROBE_BASE_URL (default http://192.168.1.192:8080,
the nginx frontend), AEGIS_PROBE_USERNAME; the password is read with getpass.
Run ``upload`` as root on the server so the quarantine copy can be hashed.
"""

from __future__ import annotations

import getpass
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

PREFIX_BYTES = 8192  # external_dataset_storage._read_prefix default
QUARANTINE = Path(os.environ.get("AEGIS_PROBE_QUARANTINE", "/var/lib/aegis-nexus/ml-quarantine"))
BASE = os.environ.get("AEGIS_PROBE_BASE_URL", "http://192.168.1.192:8080").rstrip("/")
API = BASE + "/api/v1"


def byte_class(value: int) -> str:
    if value < 0x80:
        return "ascii"
    if 0x80 <= value <= 0xBF:
        return "utf8-continuation"
    if 0xC2 <= value <= 0xF4:
        return "utf8-lead"
    return "invalid-utf8-byte"


def first_invalid_offset(data: bytes) -> int | None:
    try:
        data.decode("utf-8")
        return None
    except UnicodeDecodeError as exc:
        return exc.start


def inspect(path: Path) -> dict:
    data = path.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    body = data[3:] if bom else data
    invalid = first_invalid_offset(body)
    prefix = data[:PREFIX_BYTES]
    try:
        prefix.decode("utf-8-sig")
        prefix_result = "ok"
    except UnicodeDecodeError as exc:
        prefix_result = f"UnicodeDecodeError({exc.reason}) at prefix offset {exc.start}"
    # Same decision as the server, without the 8 KiB truncation (incremental decoder).
    import codecs

    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    try:
        decoder.decode(prefix, final=False)
        incremental = "ok"
    except UnicodeDecodeError as exc:
        incremental = f"UnicodeDecodeError({exc.reason}) at {exc.start}"
    header_end = data.find(b"\n")
    header = data[: header_end if header_end >= 0 else len(data)].rstrip(b"\r")
    if bom:
        header = header[3:]
    delimiters = {name: header.count(char) for name, char in
                  (("comma", b","), ("semicolon", b";"), ("tab", b"\t"), ("pipe", b"|"))}
    likely = max(delimiters, key=delimiters.get) if any(delimiters.values()) else "none"
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    cr = data.count(b"\r") - crlf
    mime = subprocess.run(["file", "--mime", "-b", str(path)], capture_output=True, text=True).stdout.strip()
    return {
        "file": path.name,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "file_mime": mime,
        "first_bytes_hex": data[:4].hex(" "),
        "utf8_bom": bom,
        "utf8_valid_full_file": invalid is None,
        "first_invalid_utf8_offset": None if invalid is None else invalid + (3 if bom else 0),
        "server_prefix_check_8192": prefix_result if len(data) > 0 else "empty",
        "prefix_check_incremental": incremental,
        "byte_at_8191_class": byte_class(data[PREFIX_BYTES - 1]) if len(data) >= PREFIX_BYTES else "file<8192",
        "byte_at_8192_class": byte_class(data[PREFIX_BYTES]) if len(data) > PREFIX_BYTES else "file<=8192",
        "header_delimiter_counts": delimiters,
        "likely_delimiter": likely,
        "header_columns_by_likely_delimiter": (delimiters.get(likely, 0) + 1) if likely != "none" else 1,
        "line_endings": {"CRLF": crlf, "LF": lf, "CR": cr},
    }


class Session:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self) -> str | None:
        return next((c.value for c in self.jar if "csrf" in c.name.lower()), None)

    def call(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None):
        headers = dict(headers or {})
        if method != "GET" and self.csrf():
            headers["X-CSRF-Token"] = self.csrf()
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=120) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()


def parse(body: bytes) -> dict:
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        return {}


def upload(paths: list[Path], validate: bool) -> None:
    session = Session()
    status, _, body = session.call("GET", API + "/version")
    print(json.dumps({"api_version": parse(body).get("version"), "status": status}))
    username = os.environ.get("AEGIS_PROBE_USERNAME") or input("Username: ")
    password = getpass.getpass(f"Password for {username}: ")
    status, _, body = session.call("POST", API + "/auth/login", json.dumps(
        {"username": username, "password": password}).encode(), {"Content-Type": "application/json"})
    password = None  # noqa: F841
    if status != 204:
        sys.exit(f"login failed: HTTP {status} {parse(body).get('code')}")
    for path in paths:
        data = path.read_bytes()
        correlation = f"probe-{uuid.uuid4()}"
        boundary = "aegis-probe-" + uuid.uuid4().hex
        multipart = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            "Content-Type: text/csv\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("ascii")
        started = time.strftime("%Y-%m-%dT%H:%M:%S")
        status, headers, body = session.call("POST", API + "/ml/external-datasets/uploads", multipart, {
            "Content-Type": f"multipart/form-data; boundary={boundary}", "X-Correlation-ID": correlation})
        result = parse(body)
        row = {
            "file": path.name, "source_sha256": hashlib.sha256(data).hexdigest(), "http_status": status,
            "problem_code": result.get("code"), "correlation_id": headers.get("X-Correlation-ID", correlation),
            "asset_id": result.get("id") if status == 201 else None, "started": started,
            "declared_media_type_sent": "text/csv",
            "declared_media_type_stored": result.get("declared_media_type"),
            "detected_media_type": result.get("detected_media_type"),
            "server_sha256": result.get("sha256"),
        }
        if status == 201:
            stored = QUARANTINE / result["id"]
            try:
                row["quarantine_sha256"] = hashlib.sha256(stored.read_bytes()).hexdigest()
                row["quarantine_matches_source"] = row["quarantine_sha256"] == row["source_sha256"]
            except OSError as exc:
                row["quarantine_sha256"] = f"unreadable: {exc.__class__.__name__}"
            if validate:
                status, _, body = session.call(
                    "POST", f"{API}/ml/external-datasets/uploads/{result['id']}/validation-jobs",
                    json.dumps({"dataset_name": f"incident-probe-{uuid.uuid4().hex[:8]}"}).encode(),
                    {"Content-Type": "application/json"})
                job = parse(body)
                row["validation_start_status"] = status
                if status == 202:
                    for _ in range(120):
                        status, _, body = session.call("GET", f"{API}/ml/external-datasets/validation-jobs/{job['id']}")
                        job = parse(body)
                        if job.get("status") in {"completed", "error"}:
                            break
                        time.sleep(2)
                    report = job.get("report") or {}
                    row.update({
                        "job_status": job.get("status"), "job_outcome": job.get("outcome"),
                        "job_failure_code": job.get("failure_code"),
                        "profile_rows": report.get("row_count"),
                        "profile_columns": report.get("column_count"),
                        "finding_codes": sorted({f.get("code") for f in report.get("findings", []) if f.get("code")}),
                    })
                else:
                    row["validation_problem_code"] = job.get("code")
        print(json.dumps(row, ensure_ascii=False))


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] not in {"inspect", "upload"}:
        sys.exit(__doc__)
    paths = [Path(arg) for arg in sys.argv[2:] if not arg.startswith("--")]
    if sys.argv[1] == "inspect":
        for path in paths:
            print(json.dumps(inspect(path), ensure_ascii=False))
    else:
        upload(paths, "--validate" in sys.argv)


if __name__ == "__main__":
    main()
