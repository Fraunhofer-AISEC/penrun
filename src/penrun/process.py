# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import contextlib
import io
import select
import shlex
import subprocess
import sys
import threading
import time
from compression import zstd
from dataclasses import dataclass
from pathlib import Path

from penrun.exceptions import CommandNotFoundError, PenrunError


@dataclass(frozen=True, slots=True)
class PipelineSinks:
    raw_out_path: Path
    mirror_to_stdout: bool


# Every child currently being pumped, so an interrupted batch can put them
# down (see terminate_running). Batch jobs pump from worker threads, hence
# the lock.
_running_lock = threading.Lock()
_running: set[subprocess.Popen[bytes]] = set()


def terminate_running() -> int:
    """Kill every child process currently being pumped; return how many.

    The escape hatch for a second Ctrl-C. Children normally sit in the same
    process group as us and get the terminal's SIGINT directly, so the first
    Ctrl-C is usually enough; one that blocks or ignores it would otherwise
    keep the batch's worker threads - and with them the interpreter's own
    exit - waiting indefinitely.
    """
    with _running_lock:
        procs = list(_running)
    for proc in procs:
        # Racing the child's own exit is expected and fine.
        with contextlib.suppress(OSError):
            proc.kill()
    return len(procs)


def run_pipeline(
    cmd: list[str],
    env: dict[str, str],
    sinks: PipelineSinks,
    cwd: Path | None = None,
    timeout: float | None = None,
) -> int:
    with zstd.open(sinks.raw_out_path, mode="wb") as comp_out:
        try:
            # bufsize=0: a buffered read() blocks until its buffer is full, which
            # delays the mirrored output and lets a quiet command outlive its
            # timeout.
            main_proc = subprocess.Popen(
                cmd, bufsize=0, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd
            )
        except FileNotFoundError as e:
            raise CommandNotFoundError(cmd[0]) from e
        except OSError as e:
            raise PenrunError(f"cannot execute {cmd[0]}: {e.strerror}") from e

        with _running_lock:
            _running.add(main_proc)
        try:
            return _pump(
                main_proc, comp_out, cmd=cmd, mirror_to_stdout=sinks.mirror_to_stdout, timeout=timeout
            )
        finally:
            with _running_lock:
                _running.discard(main_proc)


def _pump(
    main_proc: subprocess.Popen[bytes],
    comp_out: zstd.ZstdFile,
    *,
    cmd: list[str],
    mirror_to_stdout: bool,
    timeout: float | None,
) -> int:
    assert main_proc.stdout is not None
    main_stdout = main_proc.stdout
    timeout_error = TimeoutError(f"command timed out after {timeout}s: {shlex.join(cmd)}")
    if sys.stdout is None:  # closed by the caller: `penrun ... >&-`
        mirror_to_stdout = False
    deadline = time.monotonic() + timeout if timeout is not None else None

    try:
        while True:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                # select() doubles as the wait: it blocks until either output
                # arrives or `remaining` elapses, so we don't busy-poll.
                if remaining <= 0 or not select.select([main_stdout], [], [], remaining)[0]:
                    raise timeout_error

            chunk = main_stdout.read(io.DEFAULT_BUFFER_SIZE)
            if not chunk:
                break
            comp_out.write(chunk)
            if mirror_to_stdout:
                try:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                except BrokenPipeError:
                    # Our own stdout went away (`penrun ... | head`); the
                    # command itself is unaffected, so only stop mirroring.
                    mirror_to_stdout = False

        # The command may close its stdout long before it exits.
        try:
            return main_proc.wait(None if deadline is None else max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise timeout_error from None
    except KeyboardInterrupt:
        # The child is in our process group and got the same SIGINT, so reap
        # it and then let the interrupt through. Swallowing it here is what
        # used to let a batch march on through Ctrl-C, running every
        # remaining job to completion.
        main_proc.wait()
        raise
    except Exception:
        # A timeout, or we can't write the output (disk full): nobody would
        # read from or wait for the command anymore.
        main_proc.kill()
        main_proc.wait()
        raise
    finally:
        main_stdout.close()
