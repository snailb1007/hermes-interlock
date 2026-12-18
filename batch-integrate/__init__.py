"""Thin package wrapper: the implementation lives in ``batch_integrate``."""

from __future__ import annotations

try:
    from .batch_integrate import register
except ImportError:  # pragma: no cover - loaded as a plain directory
    from batch_integrate import register

__all__ = ["register"]
