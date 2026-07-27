# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from penrun.batch import BatchOptions, BatchRunner, InputItem
from penrun.config import Config
from penrun.locking import FileLock
from penrun.runner import Runner, RunRequest

__all__ = ["BatchOptions", "InputItem", "InvocationData", "RunOptions", "run", "run_batched"]


@dataclass(frozen=True, slots=True)
class RunOptions:
    config: Config | None = None
    tag: str = ""
    artifactsdir_override: Path | None = None
    base_override: Path | None = None
    chdir: bool = False
    include_env: bool = False


@dataclass(frozen=True, slots=True)
class InvocationData:
    # The batch's shared executable and args. Never executed directly -
    # each job's own InputItem.values is already the complete, resolved
    # command - but arg0/arg0_name give every job in the batch the same
    # {scriptname} artifacts_template placeholder, and argv is available
    # for callers that want to log/display the batch's base invocation.
    # Turning raw stdin lines/a -T template into this shape is a CLI-only
    # concern - see cli.py.
    arg0: str
    arg0_name: str | None
    argv: list[str]
    inputs: list[InputItem]


def _lock(config: Config) -> nullcontext[None] | FileLock:
    return FileLock(Path(config.lock)) if config.lock else nullcontext()


def run(cmd: list[str], options: RunOptions | None = None, *, mirror_to_stdout: bool = True) -> int:
    options = options or RunOptions()
    config = options.config or Config()
    request = RunRequest(
        cmd=cmd,
        tag=options.tag,
        artifactsdir_override=options.artifactsdir_override,
        base_override=options.base_override,
        chdir=options.chdir,
        include_env=options.include_env,
        mirror_to_stdout=mirror_to_stdout,
    )
    with _lock(config):
        return Runner(config).run(request)


def run_batched(
    data: InvocationData,
    options: RunOptions | None = None,
    *,
    named_jobs: bool = False,
    batch: BatchOptions | None = None,
) -> int:
    options = options or RunOptions()
    batch = batch or BatchOptions()
    config = options.config or Config()
    scriptname = data.arg0_name if data.arg0_name is not None else Path(data.arg0).stem
    base_request = RunRequest(
        cmd=[],
        tag=options.tag,
        artifactsdir_override=options.artifactsdir_override,
        base_override=options.base_override,
        chdir=options.chdir,
        include_env=options.include_env,
        scriptname=scriptname,
        named_jobs=named_jobs,
    )
    with _lock(config):
        return BatchRunner(Runner(config), batch, base_request).run(data.inputs)
