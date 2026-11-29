"""AEGIS-CANON-1: canonical JSON encoding and domain-separated checksums (V14.6a).

Normative rules (design addendum V14.6a, section 6):

* UTF-8 output, every string and object key normalised to Unicode NFC;
* object keys sorted by code point, duplicates after NFC are an error;
* no insignificant whitespace; ``true``/``false``/``null`` literals;
* numbers: ``int`` and ``Decimal`` only, plain notation without exponent or
  trailing zeros, ``-0`` -> ``0``; binary floats, NaN and Infinity are errors;
* UUIDs lowercase; aware datetimes as UTC ``YYYY-MM-DDTHH:MM:SS.ffffffZ``,
  naive datetimes are errors; dates as ``YYYY-MM-DD``;
* lists keep their order; sets are sorted by their encoded elements;
* message = ``b"AEGIS-CANON-1\\x00" + domain + b"\\x00" + canonical bytes``;
  public checksums are SHA-256 of the message, keyed values HMAC-SHA-256.

The encoding does not depend on locale or on Python's ``json`` module.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
import hashlib
import hmac
import unicodedata
import uuid

PREFIX = b"AEGIS-CANON-1\x00"


class CanonError(ValueError):
    pass


def _string(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    out = ['"']
    for ch in value:
        cp = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif cp < 0x20:
            out.append("\\u%04x" % cp)
        elif 0xD800 <= cp <= 0xDFFF:
            raise CanonError("lone surrogate")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _decimal(value: Decimal) -> str:
    if not value.is_finite():
        raise CanonError("NaN/Infinity not allowed")
    if value == 0:
        return "0"
    sign, digits, exponent = value.normalize().as_tuple()
    text = "".join(map(str, digits))
    if exponent >= 0:
        text = text + "0" * exponent
    else:
        point = len(text) + exponent
        text = ("0." + "0" * (-point) + text) if point <= 0 else (text[:point] + "." + text[point:])
    return ("-" if sign else "") + text


def encode(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        raise CanonError("binary floats are not allowed; convert explicitly to Decimal")
    if isinstance(value, Decimal):
        return _decimal(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, uuid.UUID):
        return _string(str(value))
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            raise CanonError("naive datetime")
        utc = value.astimezone(dt.timezone.utc)
        return _string(utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
    if isinstance(value, dt.date):
        return _string(value.isoformat())
    if isinstance(value, (set, frozenset)):
        return "[" + ",".join(sorted(encode(item) for item in value)) + "]"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(encode(item) for item in value) + "]"
    if isinstance(value, dict):
        items = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonError("object keys must be strings")
            nk = unicodedata.normalize("NFC", key)
            if nk in items:
                raise CanonError("duplicate key after NFC")
            items[nk] = item
        return "{" + ",".join(_string(k) + ":" + encode(items[k]) for k in sorted(items)) + "}"
    raise CanonError(f"unsupported type {type(value).__name__}")


def canonical_bytes(value) -> bytes:
    return encode(value).encode("utf-8")


CANON_VERSION = "AEGIS-CANON-1"

# Checksum domains (one per document kind; never reuse a domain for another schema).
PROVENANCE_DOMAIN = "aegis.ml.provenance.v1"
POLICY_SNAPSHOT_DOMAIN = "aegis.ml.policy_snapshot.v1"
FEATURE_MAPPING_DOMAIN = "aegis.ml.feature_mapping.v1"
MAPPING_ETAG_DOMAIN = "aegis.http.etag.feature_mapping.v1"
# V14.6b prepare worker (aggregates and parameters are hashed, never stored).
PREP_CONFIG_DOMAIN = "aegis.ml.prep.config.v1"
PREP_SPLIT_DOMAIN = "aegis.ml.prep.split.v1"
PREP_PREPROCESSING_DOMAIN = "aegis.ml.prep.preprocessing.v1"
PREP_RESULT_DOMAIN = "aegis.ml.prep.result.v1"
# Issue #93 experimental training (configuration, model artifact and result are hashed).
TRAIN_CONFIG_DOMAIN = "aegis.ml.train.config.v1"
TRAIN_ARTIFACT_DOMAIN = "aegis.ml.train.artifact.v1"
TRAIN_RESULT_DOMAIN = "aegis.ml.train.result.v1"


def _message(domain: str, value) -> bytes:
    if not domain or not domain.isascii() or "\x00" in domain:
        raise CanonError("domain must be non-empty ASCII without NUL")
    return PREFIX + domain.encode("ascii") + b"\x00" + canonical_bytes(value)


def digest(domain: str, value) -> str:
    return hashlib.sha256(_message(domain, value)).hexdigest()


def keyed(domain: str, key: bytes, value) -> str:
    if len(key) < 32:
        raise CanonError("keyed checksums need at least 256-bit keys")
    return hmac.new(key, _message(domain, value), "sha256").hexdigest()
