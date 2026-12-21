# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import shlex
import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from penrun.artifacts import timestamp_now
from penrun.constants import EXIT_CODE_FAILED_FIRST, EXIT_CODE_JOB_FAILED
from penrun.exceptions import PenrunError
from penrun.output import log
from penrun.process import terminate_running
from penrun.runner import Runner, RunRequest


def _ratio(count: int, total: int) -> str:
    pct = count / total * 100 if total else 0.0
    return f"{count}/{total} ({pct:.0f}%)"


def _format_duration(seconds: float) -> str:
    seconds = int(seconds)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


@dataclass(frozen=True, slots=True)
class BatchItem:
    # A single batch job's fully-resolved command (cmd[0] is the executable)
    # plus the artifacts directory name it should run under - None falls
    # back to the executable's name, same as a non-batch run (see
    # Runner._program_name). Resolving Batch/BatchJob (the public api.py
    # shape) into this is api.py's job, not batch.py's.
    cmd: list[str]
    dirname: str | None = None


@dataclass(frozen=True, slots=True)
class ScheduleOptions:
    max_workers: int = 1
    sleep: float = 0.0
    fail_fast: bool = False


class BatchRunner:
    def __init__(self, runner: Runner, options: ScheduleOptions, base_request: RunRequest) -> None:
        self._runner = runner
        self._options = options
        self._base_request = base_request

    def run(self, items: Iterable[BatchItem]) -> int:
        # All jobs of one batch share a single timestamp, so they land
        # together under one DEFAULT_BATCH_TEMPLATE run-{timestamp} dir
        # instead of each picking their own.
        items = list(items)
        self._base_request = replace(self._base_request, batch=True, timestamp=timestamp_now())
        self._update_latest(items)

        try:
            if self._options.max_workers > 1:
                return self._run_parallel(items)
            return self._run_sequential(items)
        finally:
            self._log_artifacts_root(items)

    def _log_artifacts_root(self, items: list[BatchItem]) -> None:
        # Printed once, after every job is done - Runner.run suppresses its
        # own per-job line in batch mode for exactly this reason. An empty
        # batch creates no directory, so there is nothing to point at.
        if items:
            root = self._runner.batch_artifacts_root(self._build_request(items[0]))
            log(f"Artifacts directory: {root}")

    def _update_latest(self, items: list[BatchItem]) -> None:
        # Point a single top-level LATEST at the run-{timestamp} directory
        # shared by every job of this batch, rather than each job trying
        # to maintain its own (see Runner.update_batch_latest).
        if items:
            self._runner.update_batch_latest(self._build_request(items[0]))

    def _build_request(self, item: BatchItem, *, mirror_to_stdout: bool = True) -> RunRequest:
        return replace(
            self._base_request,
            cmd=item.cmd,
            jobname=item.dirname,
            mirror_to_stdout=mirror_to_stdout,
        )

    def _run_job(self, request: RunRequest) -> int:
        # A job that can't run or times out (TimeoutError is an OSError) is a
        # failed job like any other; it must not take the batch down. A NUL
        # byte in an argument or a path is a ValueError.
        try:
            return self._runner.run(request)
        except (PenrunError, OSError, ValueError) as e:
            log(f"error: {e}")
            return EXIT_CODE_JOB_FAILED

    def _run_sequential(self, items: Iterable[BatchItem]) -> int:
        result = 0
        try:
            for item in items:
                log(f"Starting command '{shlex.join(item.cmd)}'.")
                ret = self._run_job(self._build_request(item))
                if ret != 0:
                    if self._options.fail_fast:
                        return EXIT_CODE_FAILED_FIRST
                    result = EXIT_CODE_JOB_FAILED
                time.sleep(self._options.sleep)
        except KeyboardInterrupt:
            log("Interrupted. Skipping the remaining jobs.")
            raise
        return result

    def _run_parallel(self, items: list[BatchItem]) -> int:
        # Live terminal output is disabled for job control: interleaved
        # output from parallel jobs is unreadable anyway - only the
        # compressed OUTPUT file is kept per job.
        total = len(items)
        start = time.monotonic()
        stop = threading.Event()
        lock = threading.Lock()
        active = 0
        finished = 0
        executed = 0
        succeeded = 0

        def progress(prefix: str) -> None:
            remaining = total - active - finished
            elapsed = time.monotonic() - start
            eta = _format_duration(elapsed / finished * remaining) if finished else "unknown"
            success_rate = _ratio(succeeded, executed) if executed else "n/a"
            log(
                f"{prefix} Active: {_ratio(active, total)}, "
                f"finished: {_ratio(finished, total)}, "
                f"remaining: {_ratio(remaining, total)}. "
                f"Runtime: {_format_duration(elapsed)}, ETA: {eta}. "
                f"Success rate: {success_rate}."
            )

        def job(item: BatchItem) -> int | None:
            nonlocal active, finished, executed, succeeded
            if stop.is_set():
                with lock:
                    finished += 1
                return None

            with lock:
                active += 1
                progress(f"Scheduling job '{shlex.join(item.cmd)}'.")

            ret = self._run_job(self._build_request(item, mirror_to_stdout=False))

            with lock:
                active -= 1
                finished += 1
                executed += 1
                if ret == 0:
                    succeeded += 1
                elif self._options.fail_fast:
                    stop.set()
                progress("Job terminated.")
            return ret

        failed = False
        # Deliberately not `with ThreadPoolExecutor(...)`: its __exit__ always
        # shuts down with wait=True, which on Ctrl-C means waiting for every
        # queued job - the batch would run to completion anyway, and a second
        # Ctrl-C landed inside __exit__ as a second traceback.
        executor = ThreadPoolExecutor(max_workers=self._options.max_workers)
        try:
            futures = []
            for item in items:
                if stop.is_set():
                    break
                futures.append(executor.submit(job, item))
                time.sleep(self._options.sleep)

            for future in futures:
                ret = future.result()
                if ret is not None and ret != 0:
                    failed = True
        except KeyboardInterrupt:
            # Only the main thread ever sees Ctrl-C; the workers keep pumping
            # their children. Stop feeding the queue, then give what is
            # already running a chance to wind down.
            stop.set()
            self._await_interrupted(executor)
            raise
        finally:
            # wait=False: every submitted future has been awaited above, or
            # deliberately abandoned in the handler - nothing left to block on.
            executor.shutdown(wait=False)

        if failed:
            return EXIT_CODE_FAILED_FIRST if self._options.fail_fast else EXIT_CODE_JOB_FAILED
        return 0

    def _await_interrupted(self, executor: ThreadPoolExecutor) -> None:
        log("Interrupted. Waiting for the running jobs; press Ctrl-C again to kill them.")
        try:
            executor.shutdown(wait=True, cancel_futures=True)
        except KeyboardInterrupt:
            killed = terminate_running()
            log(f"Killing {killed} still-running job(s).")
