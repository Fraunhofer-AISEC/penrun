# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from penrun.batch import BatchItem, BatchOptions, BatchRunner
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
class InputItem:
    # The args to run after arg0 - never arg0 itself, see InvocationData.
    values: list[str]
    # None falls back to the effective arg0's name (see InvocationData.arg0_name).
    dirname: str | None = None
    # Overrides InvocationData.arg0 for just this job, so one batch can mix
    # different executables (e.g. plain per-line commands) while jobs that
    # share InvocationData.arg0/argv don't have to repeat them.
    arg0: str | None = None


@dataclass(frozen=True, slots=True)
class InvocationData:
    # The default executable for jobs that don't set their own InputItem.arg0.
    arg0: str
    # Flags shared by every job, inserted between arg0 and InputItem.values.
    argv: list[str] = field(default_factory=list)
    # Overrides the {scriptname} artifacts_template placeholder (and the
    # dirname fallback) for every job; None derives it from each job's own
    # effective arg0, same as a non-batch run.
    arg0_name: str | None = None
    inputs: list[InputItem] = field(default_factory=list)


def _lock(config: Config) -> nullcontext[None] | FileLock:
    return FileLock(Path(config.lock)) if config.lock else nullcontext()


def _resolve(data: InvocationData, item: InputItem) -> BatchItem:
    arg0 = item.arg0 if item.arg0 is not None else data.arg0
    return BatchItem(cmd=[arg0, *data.argv, *item.values], dirname=item.dirname)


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
    base_request = RunRequest(
        cmd=[],
        tag=options.tag,
        artifactsdir_override=options.artifactsdir_override,
        base_override=options.base_override,
        chdir=options.chdir,
        include_env=options.include_env,
        scriptname=data.arg0_name,
        named_jobs=named_jobs,
    )
    items = [_resolve(data, item) for item in data.inputs]
    with _lock(config):
        return BatchRunner(Runner(config), batch, base_request).run(items)
