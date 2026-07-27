# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import io
import select
import shlex
import subprocess
import sys
import time
from compression import zstd
from dataclasses import dataclass
from pathlib import Path

from penrun.exceptions import CommandNotFoundError


@dataclass(frozen=True, slots=True)
class PipelineSinks:
    raw_out_path: Path
    mirror_to_stdout: bool


def run_pipeline(
    cmd: list[str],
    env: dict[str, str],
    sinks: PipelineSinks,
    cwd: Path | None = None,
    timeout: float | None = None,
) -> int:
    with zstd.open(sinks.raw_out_path, mode="wb") as comp_out:
        try:
            main_proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd
            )
        except FileNotFoundError as e:
            raise CommandNotFoundError(cmd[0]) from e

        return _pump(main_proc, comp_out, cmd=cmd, mirror_to_stdout=sinks.mirror_to_stdout, timeout=timeout)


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
    deadline = time.monotonic() + timeout if timeout is not None else None

    try:
        while True:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                # select() doubles as the wait: it blocks until either output
                # arrives or `remaining` elapses, so we don't busy-poll.
                if remaining <= 0 or not select.select([main_stdout], [], [], remaining)[0]:
                    main_proc.kill()
                    main_proc.wait()
                    raise TimeoutError(f"command timed out after {timeout}s: {shlex.join(cmd)}")

            chunk = main_stdout.read(io.DEFAULT_BUFFER_SIZE)
            if not chunk:
                break
            comp_out.write(chunk)
            if mirror_to_stdout:
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
    except BrokenPipeError, KeyboardInterrupt:
        pass
    finally:
        main_stdout.close()

    return main_proc.wait()
