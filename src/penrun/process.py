# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import subprocess
import sys
from compression import zstd
from dataclasses import dataclass
from pathlib import Path

from penrun.exceptions import CommandNotFoundError

_CHUNK_SIZE = 65536


@dataclass(frozen=True, slots=True)
class PipelineSinks:
    raw_out_path: Path
    mirror_to_stdout: bool


def run_pipeline(cmd: list[str], env: dict[str, str], sinks: PipelineSinks, cwd: Path | None = None) -> int:
    with zstd.open(sinks.raw_out_path, mode="wb") as comp_out:
        try:
            main_proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=cwd
            )
        except FileNotFoundError as e:
            raise CommandNotFoundError(cmd[0]) from e

        return _pump(main_proc, comp_out, mirror_to_stdout=sinks.mirror_to_stdout)


def _pump(
    main_proc: subprocess.Popen[bytes],
    comp_out: zstd.ZstdFile,
    *,
    mirror_to_stdout: bool,
) -> int:
    assert main_proc.stdout is not None
    main_stdout = main_proc.stdout

    try:
        for chunk in iter(lambda: main_stdout.read(_CHUNK_SIZE), b""):
            comp_out.write(chunk)
            if mirror_to_stdout:
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        main_stdout.close()

    return main_proc.wait()
