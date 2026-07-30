# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from penrun.batch import BatchItem, BatchRunner, ScheduleOptions
from penrun.config import Config
from penrun.locking import FileLock
from penrun.runner import Runner, RunRequest

__all__ = ["Batch", "BatchJob", "RunOptions", "ScheduleOptions", "run", "run_batched"]


@dataclass(frozen=True, slots=True)
class RunOptions:
    config: Config | None = None
    tag: str = ""
    scriptname: str | None = None
    artifacts_dir: Path | None = None
    artifacts_base: Path | None = None
    chdir: bool = False
    include_env: bool = False
    # Kill COMMAND and raise a TimeoutError if it runs longer than this many
    # seconds. None (the default) means: never time out.
    timeout: float | None = None
    # Opt-in expansion of the artifacts placeholders (plus {artifacts}) into
    # cmd's arguments via str.format - see RunRequest.expand.
    expand: bool = False


@dataclass(frozen=True, slots=True)
class BatchJob:
    # The args to run after the executable - never the executable itself,
    # see Batch.
    args: list[str]
    # None falls back to the effective executable's name (see Batch.executable_name).
    dirname: str | None = None
    # Overrides Batch.executable for just this job, so one batch can mix
    # different executables (e.g. plain per-line commands) while jobs that
    # share Batch.executable/shared_args don't have to repeat them.
    executable: str | None = None


@dataclass(frozen=True, slots=True)
class Batch:
    # The default executable for jobs that don't set their own BatchJob.executable.
    executable: str
    # Args shared by every job, inserted between executable and BatchJob.args.
    shared_args: list[str] = field(default_factory=list)
    # Overrides the {scriptname} artifacts_template placeholder (and the
    # dirname fallback) for every job; None derives it from each job's own
    # effective executable, same as a non-batch run.
    executable_name: str | None = None
    jobs: list[BatchJob] = field(default_factory=list)


def _lock(config: Config) -> nullcontext[None] | FileLock:
    return FileLock(Path(config.lock)) if config.lock else nullcontext()


def _resolve(batch: Batch, job: BatchJob) -> BatchItem:
    executable = job.executable if job.executable is not None else batch.executable
    return BatchItem(cmd=[executable, *batch.shared_args, *job.args], dirname=job.dirname)


def run(cmd: list[str], options: RunOptions | None = None, *, mirror_to_stdout: bool = True) -> int:
    options = options or RunOptions()
    config = options.config or Config()
    request = RunRequest(
        cmd=cmd,
        tag=options.tag,
        scriptname=options.scriptname,
        artifactsdir_override=options.artifacts_dir,
        base_override=options.artifacts_base,
        chdir=options.chdir,
        include_env=options.include_env,
        mirror_to_stdout=mirror_to_stdout,
        timeout=options.timeout,
        expand=options.expand,
    )
    with _lock(config):
        return Runner(config).run(request)


def run_batched(
    batch: Batch,
    options: RunOptions | None = None,
    *,
    group_by_executable: bool = False,
    schedule: ScheduleOptions | None = None,
) -> int:
    options = options or RunOptions()
    schedule = schedule or ScheduleOptions()
    config = options.config or Config()
    base_request = RunRequest(
        cmd=[],
        tag=options.tag,
        artifactsdir_override=options.artifacts_dir,
        base_override=options.artifacts_base,
        chdir=options.chdir,
        include_env=options.include_env,
        timeout=options.timeout,
        expand=options.expand,
        scriptname=batch.executable_name or options.scriptname,
        group_by_executable=group_by_executable,
    )
    items = [_resolve(batch, job) for job in batch.jobs]
    with _lock(config):
        return BatchRunner(Runner(config), schedule, base_request).run(items)
