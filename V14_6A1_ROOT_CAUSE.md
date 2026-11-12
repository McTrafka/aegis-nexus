# V14.6a.1 — Root Cause Analysis: CSV Encoding Failure

**Status:** INCONCLUSIVE FOR THE REPORTED INSTANCE; CURRENT BASELINE HARDENED BY REGRESSION COVERAGE

## Reported symptom

The reported response was HTTP 422 with `ml.dataset.encoding_invalid` and the detail that CSV, JSON and NDJSON must use UTF-8. The reported CSV files were described as UTF-8 with a leading `EF BB BF` BOM.

## Reproduction result

On baseline `2db4c9c`, a valid CSV with `EF BB BF` followed by UTF-8 CSV bytes is accepted by the quarantine stage and parsed with a first column named `feature`, not `\ufefffeature`.

The result follows directly from two independent operations:

1. `external_dataset_storage._validate_text()` uses `prefix.decode("utf-8-sig")`.
2. `external_dataset_readers.read_csv_records()` uses `path.open(..., encoding="utf-8-sig", newline="")`.

The added tests make this behavior executable and protect the raw-byte checksum requirement.

## Established facts

- The uploader computes SHA-256 over raw chunks before textual validation.
- The temporary quarantine object is validated in place and atomically renamed; no decoded content is written back.
- Invalid UTF-8 raises the documented upload problem without including the user payload in the response.
- CRLF and LF records parse correctly. Embedded quoted CRLF remains CRLF in the parsed value; this is preservation, not a hidden normalization.

## What cannot be concluded

The supplied correlation ID and filename alone do not identify the byte stream processed by the failing deployment. Without the original payload and the deployment build, none of the following can be ruled in or out:

- bytes different from the stated file (for example, a non-UTF-8 re-save or intermediary transformation);
- a deployment older than `2db4c9c` or not built from the inspected source;
- a gateway/client upload transformation;
- an error emitted before the inspected application path.

## Root-cause conclusion

**BOM is not the root cause in the inspected source revision.** The reported error is not reproducible from a synthetically generated UTF-8-BOM payload on that revision. The specific incident remains unresolved until the original failing bytes and deployed build identity are available.

## Recommended evidence for closure

1. Preserve the original file as bytes and record its SHA-256 before any editor opens it.
2. Record the backend image/commit and request correlation ID for a controlled retry.
3. Upload the unmodified bytes to an isolated environment and compare the stored quarantine SHA-256 with the pre-upload SHA-256.
4. Run validation separately; quarantine acceptance does not imply training eligibility or approval.
