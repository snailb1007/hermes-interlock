"""The host-wide verification queue: one preset, one lock, no orphans.

Why a single lock for every board: two boards building at once is exactly the
memory thrash this queue exists to prevent, so the lock lives on the shared
``state_dir`` (``$HERMES_GATE_STATE_DIR``, default ``<hermes_root>/worktree-gate``)
and is taken by every ``verify`` run regardless of board. A second, per-preset
guard serialises the same preset name even if a caller reaches this module
without the host lock; ``lock_free`` presets skip only that second guard, never
the host lock.

Child environment: the preset process gets ``SAFE_ENV`` (plus the host's
``extra_safe_env`` and the preset's host-only ``env_by_profile`` names) and
``HERMES_EVIDENCE_DIR``. Nothing else is inherited, so an agent's tokens and
cloud credentials never reach a build script. ``/bin/sh`` itself adds ``PWD``,
``SHLVL`` and ``_`` (the macOS loader adds ``__CF_USER_TEXT_ENCODING``); none of
those carries parent environment data.

Timeout: the preset runs with ``start_new_session=True`` so it is a process
group leader. On timeout the whole group gets ``SIGTERM``, then ``SIGKILL``
after ``grace_seconds``; the direct child is always reaped, and the stream
readers are joined, so no zombie or orphan survives - including children of
``cleanup_hooks``, which are supervised the same way.

Output: stdout and stderr are drained concurrently by reader threads, written
to ``stdout.log`` / ``stderr.log`` inside the run's evidence directory, and
truncated at ``max_capture_bytes`` per stream (the rest is still read and
dropped, so a chatty preset cannot deadlock on a full pipe). Both paths are
returned in :attr:`Result.output_paths` so a receipt can point at them.
"""

from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from .errors import ContractError
from .manifest import Preset

#: Names copied from the parent environment into a preset process.
SAFE_ENV: tuple[str, ...] = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "TERM",
    "SHELL",
    "USER",
    "LOGNAME",
)

HOST_LOCK_NAME = "verify.lock"
PRESET_LOCKS_SUBDIR = "locks"
DEFAULT_GRACE_SECONDS = 5.0
DEFAULT_HOOK_TIMEOUT_SECONDS = 60
MAX_CAPTURE_BYTES = 4 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
TIMEOUT_EXIT_CODE = 124


@dataclass(frozen=True)
class Result:
    """What one supervised run produced."""

    exit_code: int
    timed_out: bool
    started: float
    ended: float
    output_paths: tuple[Path, Path]
    evidence_dir: Path
    cleanup: tuple[str, ...] = ()


def host_lock_path(state_dir: Path | str) -> Path:
    return Path(state_dir) / HOST_LOCK_NAME


def preset_lock_path(state_dir: Path | str, preset: str) -> Path:
    return Path(state_dir) / PRESET_LOCKS_SUBDIR / f"{preset}.lock"


@contextmanager
def _flock(path: Path, timeout_seconds: float, what: str):
    """Exclusive ``flock`` with a bounded wait; ``LOCK_TIMEOUT`` when it expires."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + max(float(timeout_seconds), 0.0)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise ContractError("LOCK_TIMEOUT", f"{what} ({path})") from exc
                time.sleep(0.05)
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()} {what}\n".encode())
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _child_env(
    preset: Preset,
    evidence_dir: Path,
    *,
    env: Mapping[str, str] | None,
    extra_safe_env: Sequence[str],
    profile: str,
) -> dict[str, str]:
    source = os.environ if env is None else env
    names = [*SAFE_ENV, *extra_safe_env, *preset.env_by_profile.get(profile, ())]
    child = {name: source[name] for name in names if name in source}
    child["HERMES_EVIDENCE_DIR"] = str(evidence_dir)
    return child


def _drain(pipe: IO[bytes], sink: Path, limit: int) -> None:
    written = 0
    try:
        with sink.open("wb") as handle:
            while True:
                chunk = pipe.read(CHUNK_BYTES)
                if not chunk:
                    break
                room = limit - written
                if room > 0:
                    handle.write(chunk[:room])
                    written += min(len(chunk), room)
    except (OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except OSError:  # pragma: no cover - the FD is normally ours to close
            pass


def _kill_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _settle(threads: Sequence[threading.Thread], pipes: Sequence[IO[bytes]], pid: int, grace: float) -> None:
    """Join the readers; a straggler still holding the pipe is killed, not waited on."""
    for thread in threads:
        thread.join(grace)
    if any(thread.is_alive() for thread in threads):
        _kill_group(pid, signal.SIGKILL)
        for thread in threads:
            thread.join(grace)
    for pipe in pipes:
        if not pipe.closed:
            try:
                pipe.close()
            except OSError:  # pragma: no cover - closing twice is harmless
                pass
    for thread in threads:
        thread.join(grace)


def _supervise(
    command: str,
    *,
    cwd: Path,
    env: Mapping[str, str],
    out_path: Path,
    err_path: Path,
    timeout: float | None,
    grace_seconds: float,
    max_capture_bytes: int,
) -> tuple[int, bool]:
    """Run ``command`` in its own session; return ``(exit_code, timed_out)``."""
    proc = subprocess.Popen(
        command,
        shell=True,
        cwd=str(cwd),
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    assert proc.stdout is not None and proc.stderr is not None
    pipes: tuple[IO[bytes], IO[bytes]] = (proc.stdout, proc.stderr)
    threads = [
        threading.Thread(target=_drain, args=(proc.stdout, out_path, max_capture_bytes), daemon=True),
        threading.Thread(target=_drain, args=(proc.stderr, err_path, max_capture_bytes), daemon=True),
    ]
    for thread in threads:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            pass
        _kill_group(proc.pid, signal.SIGKILL)
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:  # pragma: no cover - SIGKILL to the group always lands
            pass
    exit_code = TIMEOUT_EXIT_CODE if timed_out else int(proc.returncode)
    _settle(threads, pipes, proc.pid, grace_seconds)
    return exit_code, timed_out


def _evidence_dir(state_dir: Path, board: str, task: str, preset: str, started: float) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(started))
    return Path(state_dir) / "logs" / f"{board}--{task}--{preset}--{stamp}-{os.getpid()}"


def run_preset(
    preset: Preset,
    *,
    board: str,
    task: str,
    repo_root: Path | str,
    state_dir: Path | str,
    lock_timeout_seconds: float = 600,
    env: Mapping[str, str] | None = None,
    extra_safe_env: Sequence[str] = (),
    profile: str = "",
    grace_seconds: float = DEFAULT_GRACE_SECONDS,
    hook_timeout_seconds: float = DEFAULT_HOOK_TIMEOUT_SECONDS,
    max_capture_bytes: int = MAX_CAPTURE_BYTES,
    default_timeout_seconds: float = 0,
) -> Result:
    """Run one preset behind the host-wide lock and return its captured result.

    ``preset.lock_free`` skips only the per-preset guard; the host lock is
    always taken. The preset's ``timeout_seconds`` wins; when it is 0 the host's
    ``cmd_timeout_seconds`` (``default_timeout_seconds``) applies, and only a
    zero there means no timeout.
    """
    state = Path(state_dir)
    options = {
        "board": board,
        "task": task,
        "repo_root": Path(repo_root),
        "state": state,
        "env": env,
        "extra_safe_env": extra_safe_env,
        "profile": profile,
        "grace_seconds": grace_seconds,
        "hook_timeout_seconds": hook_timeout_seconds,
        "max_capture_bytes": max_capture_bytes,
        "default_timeout_seconds": default_timeout_seconds,
    }
    with _flock(host_lock_path(state), lock_timeout_seconds, f"verify {board}/{task}"):
        if preset.lock_free:
            return _run(preset, **options)
        with _flock(preset_lock_path(state, preset.name), lock_timeout_seconds, f"preset {preset.name}"):
            return _run(preset, **options)


def _run(
    preset: Preset,
    *,
    board: str,
    task: str,
    repo_root: Path,
    state: Path,
    env: Mapping[str, str] | None,
    extra_safe_env: Sequence[str],
    profile: str,
    grace_seconds: float,
    hook_timeout_seconds: float,
    max_capture_bytes: int,
    default_timeout_seconds: float,
) -> Result:
    cwd = repo_root / preset.workdir if preset.workdir else repo_root
    if not cwd.is_dir():
        raise ContractError("WORKTREE_MISSING", str(cwd))
    started = time.time()
    run_dir = _evidence_dir(state, board, task, preset.name, started)
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path, err_path = run_dir / "stdout.log", run_dir / "stderr.log"
    child_env = _child_env(preset, run_dir, env=env, extra_safe_env=extra_safe_env, profile=profile)

    exit_code, timed_out = _supervise(
        preset.command,
        cwd=cwd,
        env=child_env,
        out_path=out_path,
        err_path=err_path,
        timeout=preset.timeout_seconds or default_timeout_seconds or None,
        grace_seconds=grace_seconds,
        max_capture_bytes=max_capture_bytes,
    )

    cleanup: list[str] = []
    for index, hook in enumerate(preset.cleanup_hooks):
        hook_code, hook_timed_out = _supervise(
            hook,
            cwd=cwd,
            env=child_env,
            out_path=run_dir / f"cleanup-{index}-stdout.log",
            err_path=run_dir / f"cleanup-{index}-stderr.log",
            timeout=hook_timeout_seconds,
            grace_seconds=grace_seconds,
            max_capture_bytes=max_capture_bytes,
        )
        if hook_timed_out:
            cleanup.append(f"cleanup_hooks[{index}] killed after {hook_timeout_seconds}s")
        elif hook_code != 0:
            cleanup.append(f"cleanup_hooks[{index}] exited {hook_code}")

    return Result(
        exit_code=exit_code,
        timed_out=timed_out,
        started=started,
        ended=time.time(),
        output_paths=(out_path, err_path),
        evidence_dir=run_dir,
        cleanup=tuple(cleanup),
    )
