"""HMAC-SHA256 review receipts.

Integrity only: if the key is readable by the same OS user as the agent, a
hostile agent can read it and sign its own receipt. Real authentication needs a
separate OS UID or the OS keychain.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .errors import ContractError

KEY_MIN_BYTES = 32
KEY_MODE = 0o600


def validate_key(path: str | Path, *, forbidden_roots: tuple[Path, ...] = ()) -> bytes:
    """Read a receipt key, refusing anything an agent could have planted."""
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", "key path must be absolute")
    if candidate.is_symlink() or not candidate.is_file():
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", "key must be a regular file, not a symlink")
    resolved = candidate.resolve()
    for root in forbidden_roots:
        try:
            resolved.relative_to(Path(root).resolve())
        except ValueError:
            continue
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", f"key must live outside {root}")
    if stat.S_IMODE(candidate.stat().st_mode) & 0o077:
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", "key must be mode 0600")
    key = candidate.read_bytes()
    if len(key) < KEY_MIN_BYTES:
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", f"key must be at least {KEY_MIN_BYTES} bytes")
    return key


def keygen(out: str | Path, *, force: bool = False) -> Path:
    """Create a 0600 key; never overwrite, a silent overwrite invalidates every receipt."""
    path = Path(out).expanduser()
    if path.exists() and not force:
        raise ContractError("RECEIPT_KEY_UNAVAILABLE", f"{path} already exists; refusing to overwrite")
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if force else os.O_EXCL)
    fd = os.open(path, flags, KEY_MODE)
    try:
        os.fchmod(fd, KEY_MODE)
        os.write(fd, secrets.token_bytes(KEY_MIN_BYTES))
    finally:
        os.close(fd)
    return path


def canonical(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign(key: bytes, payload: Mapping[str, Any]) -> str:
    return hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()


def verify(key: bytes, payload: Mapping[str, Any], signature: str) -> bool:
    return hmac.compare_digest(sign(key, payload), signature.strip().lower())


def build_receipt(
    *, board: str, task: str, head: str, preset: str, exit_code: int, started: float, ended: float, runner: str
) -> dict[str, Any]:
    return {
        "board": board,
        "task": task,
        "head": head,
        "preset": preset,
        "exit_code": exit_code,
        "started": round(started, 3),
        "ended": round(ended, 3),
        "runner": runner,
        "recorded_at": round(time.time(), 3),
    }


def write_receipt(receipts_dir: Path, board: str, task: str, receipt: Mapping[str, Any], signature: str) -> Path:
    """Atomically store one receipt; the file name is stable per (board, task, head, preset)."""
    receipts_dir.mkdir(parents=True, exist_ok=True)
    target = receipts_dir / f"{board}--{task}--{receipt['head'][:12]}--{receipt['preset']}.json"
    tmp = target.with_suffix(".json.tmp")
    body = {"receipt": dict(receipt), "signature": signature}
    tmp.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def read_receipt(path: Path) -> tuple[dict[str, Any], str]:
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContractError("RECEIPT_INVALID", f"{path}: {exc}") from exc
    if not isinstance(body, dict) or "receipt" not in body or "signature" not in body:
        raise ContractError("RECEIPT_INVALID", f"{path}: malformed")
    return body["receipt"], str(body["signature"])
