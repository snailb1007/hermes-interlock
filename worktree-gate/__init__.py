"""Thin package wrapper: the implementation lives in ``worktree_gate``."""

from __future__ import annotations

try:
    from .worktree_gate import register
except ImportError:  # pragma: no cover - loaded as a plain directory
    from worktree_gate import register

__all__ = ["register"]
