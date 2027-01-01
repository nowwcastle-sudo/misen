"""Shared stdlib-only I/O, hashing, normalization, security guards, and PII/secret SSOT."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import Any, Callable
from urllib.parse import unquote, urlsplit


def atomic_write_bytes(path: Path | str, data: bytes) -> Path:
    """Write bytes atomically via a temporary sibling file and ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


def atomic_write_text(path: Path | str, text: str, *, encoding: str = "utf-8", newline: str = "\n") -> Path:
    """Write text atomically with optional line-ending normalization."""
    body = text.replace("\r\n", "\n").replace("\n", newline) if newline else text
    return atomic_write_bytes(path, body.encode(encoding))


def atomic_write_json(
    path: Path | str,
    value: Any,
    *,
    indent: int | None = 2,
    sort_keys: bool = True,
    allow_nan: bool = False,
) -> Path:
    """Serialize ``value`` as UTF-8 JSON with trailing newline and write atomically."""
    payload = json.dumps(value, ensure_ascii=False, indent=indent, sort_keys=sort_keys, allow_nan=allow_nan) + "\n"
    return atomic_write_text(path, payload)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str, chunk_size: int = 1 << 20) -> str:
    """Stream ``path`` in 1 MiB chunks and return its lowercase hex SHA-256 digest."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_sha256(value: Any) -> str:
    return sha256_bytes(canonical_json(value).encode("utf-8"))


QUOTE_RE = re.compile(r'["“‘「『][^"”’」』\n]{1,300}["”’」』]')
SPEAKER_LINE_RE = re.compile(r"^\*\*([^*\n]{1,20})\*\*\s*\|\s*(.+)$")
SCRIPT_LINE_RE = re.compile(r"^([가-힣A-Za-z][가-힣A-Za-z0-9_ ]{0,11})\s*[:：]\s*(.+)$")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def nfc(value: str | None) -> str:
    return unicodedata.normalize("NFC", (value or "").replace("\r\n", "\n"))


def squash(value: str | None) -> str:
    return re.sub(r"\s+", "", nfc(value))


PRIVATE_KEY_RE = re.compile("-----BEGIN " + r"[A-Z ]*" + "PRIVATE KEY" + "-----", re.I)
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?![\w-])")
RRN_RE = re.compile(r"(?<!\d)\d{6}-[1-4]\d{6}(?!\d)")
_RRN_FLEX_RE = re.compile(r"(?<!\d)\d{6}[-\s]?[1-8]\d{6}(?!\d)")
KR_PHONE_RE = re.compile(r"(?<!\d)(?:\+82[- .]?(?:0)?|0)1[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)")
API_TOKEN_RE = re.compile("|".join([
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    r"\bgithub_pat_[A-Za-z0-9_]{30,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bAIza[0-9A-Za-z_-]{35}\b",
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    r"\bhf_[A-Za-z0-9]{30,}",
    r"\bntn_[A-Za-z0-9]{20,}",
    r"\bsecret_[A-Za-z0-9]{30,}",
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
]))
CREDENTIAL_ASSIGN_RE = re.compile(
    r"\b(?:api[_-]?key|secret|token|passwd|password|authorization|bearer)\b[\"']?\s*[:=]\s*[\"']?"
    r"(?P<value>[A-Za-z0-9_\-./+=]{16,})",
    re.I,
)
_SHOWCASE_CREDENTIAL_RE = re.compile(
    r"\b(?:authorization[=:]\s*)?bearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"(?:api[ _-]?key|access[ _-]?token|session[ _-]?token|secret|passwd|password|cookie|"
    r"비밀번호|토큰|계좌번호|주민등록번호)\s*[=:]\s*['\x22]?[^\s'\x22,;}{]{3,}",
    re.I,
)
SENSITIVE_KEYS_RE = re.compile(
    r"^(?:api[ _-]?key|(?:access|refresh|session|auth)[ _-]?token|secret|password|cookie|authorization|"
    r"email|phone|rrn|account[ _-]?number|비밀번호|토큰|계좌번호|주민등록번호|연락처)$",
    re.I,
)
SENSITIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", PRIVATE_KEY_RE),
    ("email_address", EMAIL_RE),
    ("resident_registration_number", RRN_RE),
    ("kr_phone", KR_PHONE_RE),
    ("api_key_or_token", API_TOKEN_RE),
    ("credential_assignment", CREDENTIAL_ASSIGN_RE),
)


def redact(value: str) -> str:
    """First two characters (when length >= 6), total length, and an 8-hex SHA-256 prefix."""
    digest = hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:8]
    shown = value[:2] if len(value) >= 6 else ""
    return f"{shown}*** (len={len(value)}, sha256:{digest})"


def has_sensitive_data(
    value: object,
    *,
    allow_email: Callable[[str], bool] | None = None,
    allow_secret: Callable[[re.Match[str]], bool] | None = None,
    strict: bool = True,
) -> bool:
    """Recursively detect PII/secrets in strings, lists, or dicts."""
    if isinstance(value, str):
        text = unquote(value)
        if PRIVATE_KEY_RE.search(text) or RRN_RE.search(text) or KR_PHONE_RE.search(text) or API_TOKEN_RE.search(text):
            return True
        if strict and (_RRN_FLEX_RE.search(text) or _SHOWCASE_CREDENTIAL_RE.search(text)):
            return True
        for match in EMAIL_RE.finditer(text):
            if allow_email is None or not allow_email(match.group(0)):
                return True
        for match in CREDENTIAL_ASSIGN_RE.finditer(text):
            if allow_secret is None or not allow_secret(match):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(has_sensitive_data(item, allow_email=allow_email, allow_secret=allow_secret, strict=strict)
                   for item in value)
    if isinstance(value, dict):
        return any(
            (bool(item) and SENSITIVE_KEYS_RE.fullmatch(str(key)))
            or has_sensitive_data(key, allow_email=allow_email, allow_secret=allow_secret, strict=strict)
            or has_sensitive_data(item, allow_email=allow_email, allow_secret=allow_secret, strict=strict)
            for key, item in value.items()
        )
    return False


IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_identifier(value: str, label: str = "identifier") -> str:
    """Allow only non-empty ASCII ``[A-Za-z0-9_-]+`` identifiers."""
    if not isinstance(value, str) or not value or not IDENTIFIER_RE.fullmatch(value):
        raise ValueError(f"{label} must match {IDENTIFIER_RE.pattern}")
    return value


def safe_resolve_under(base: Path | str, relative: Path | str, label: str = "path") -> Path:
    """Resolve ``relative`` (or an already-resolved path inside ``base``) strictly under ``base``."""
    if not isinstance(relative, (str, os.PathLike)):
        raise ValueError(f"{label}: relative path required")
    rel_str = os.fspath(relative)
    if not isinstance(rel_str, str) or not rel_str.strip():
        raise ValueError(f"{label}: empty path is not allowed")
    if "\x00" in rel_str:
        raise ValueError(f"{label}: NUL byte in path")
    rel_path = Path(rel_str)
    win_path = PureWindowsPath(rel_str)
    if win_path.drive and not win_path.is_absolute():
        raise ValueError(f"{label}: absolute or anchored path is not allowed ({rel_str!r})")

    base_path = Path(base)
    base_resolved = base_path.resolve()
    if rel_path.is_absolute():
        if rel_path.is_relative_to(base_path):
            rel_path = rel_path.relative_to(base_path)
        elif rel_path.is_relative_to(base_resolved):
            rel_path = rel_path.relative_to(base_resolved)
        else:
            cand_resolved = rel_path.resolve()
            if not cand_resolved.is_relative_to(base_resolved):
                raise ValueError(f"{label}: path escapes base directory ({rel_str!r})")
            rel_path = cand_resolved.relative_to(base_resolved)
    elif (
        rel_path.anchor
        or rel_path.drive
        or win_path.is_absolute()
        or win_path.anchor
        or win_path.drive
    ):
        raise ValueError(f"{label}: absolute or anchored path is not allowed ({rel_str!r})")

    cur = base_resolved
    for part in rel_path.parts:
        if part in ("", "."):
            continue
        cur = cur / part
        if cur.is_symlink():
            if not cur.resolve().is_relative_to(base_resolved):
                raise ValueError(f"{label}: symlink escapes base directory ({rel_str!r})")

    target_resolved = (base_resolved / rel_path).resolve()
    if not target_resolved.is_relative_to(base_resolved):
        raise ValueError(f"{label}: path escapes base directory ({rel_str!r})")
    return target_resolved


def validate_http_url(url: str, *, require_https: bool = False, label: str = "url") -> str:
    """Allow only ``http`` / ``https`` URLs with a hostname and no whitespace or control characters."""
    if not isinstance(url, str) or not url or re.search(r"[\s\\\x00-\x1f]", url):
        raise ValueError(f"{label}: invalid URL")
    parsed = urlsplit(url)
    allowed = {"https"} if require_https else {"http", "https"}
    if parsed.scheme.lower() not in allowed or not parsed.hostname:
        scheme_desc = "https" if require_https else "http/https"
        raise ValueError(f"{label}: URL must use {scheme_desc} with a hostname")
    return url
