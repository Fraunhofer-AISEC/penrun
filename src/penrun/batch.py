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
from penrun.output import log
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
class BatchOptions:
    jobs: int = 1
    sleep: float = 0.0
    until: bool = False
    template: str | None = None


class BatchRunner:
    def __init__(self, runner: Runner, options: BatchOptions, base_request: RunRequest) -> None:
        self._runner = runner
        self._options = options
        self._base_request = base_request

    def run(self, fragments: Iterable[str]) -> int:
        # All jobs of one batch share a single timestamp, so they land
        # together under one DEFAULT_BATCH_TEMPLATE run-{timestamp} dir
        # instead of each picking their own.
        fragments = list(fragments)
        self._base_request = replace(self._base_request, batch=True, timestamp=timestamp_now())
        self._update_latest(fragments)

        if self._options.jobs > 1:
            return self._run_parallel(fragments)
        return self._run_sequential(fragments)

    def _update_latest(self, fragments: list[str]) -> None:
        # Point a single top-level LATEST at the run-{timestamp} directory
        # shared by every job of this batch, rather than each job trying
        # to maintain its own (see Runner.update_batch_latest).
        for fragment in fragments:
            cmd = self._build_cmd(fragment)
            if cmd is not None:
                request = replace(self._base_request, cmd=cmd, fragment=fragment)
                self._runner.update_batch_latest(request)
                return

    def _build_cmd(self, fragment: str) -> list[str] | None:
        template = self._options.template
        cmd_str = template.replace("{1}", fragment) if template else fragment
        try:
            cmd = shlex.split(cmd_str)
        except ValueError as e:
            log(f"error: invalid command '{cmd_str}': {e}")
            return None
        return cmd or None

    def _run_sequential(self, fragments: Iterable[str]) -> int:
        result = 0
        for fragment in fragments:
            cmd = self._build_cmd(fragment)
            if cmd is not None:
                log(f"Starting command '{shlex.join(cmd)}'.")
                request = replace(self._base_request, cmd=cmd, fragment=fragment)
                ret = self._runner.run(request)
                if ret != 0:
                    if self._options.until:
                        return EXIT_CODE_FAILED_FIRST
                    result = EXIT_CODE_JOB_FAILED
            time.sleep(self._options.sleep)
        return result

    def _run_parallel(self, fragments: list[str]) -> int:
        # Live terminal output is disabled for job control: interleaved
        # output from parallel jobs is unreadable anyway - only the
        # compressed OUTPUT file is kept per job.
        total = len(fragments)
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

        def job(fragment: str) -> int | None:
            nonlocal active, finished, executed, succeeded
            if stop.is_set():
                with lock:
                    finished += 1
                return None
            cmd = self._build_cmd(fragment)
            if cmd is None:
                with lock:
                    finished += 1
                return None

            with lock:
                active += 1
                progress(f"Scheduling job '{fragment}'.")

            request = replace(
                self._base_request,
                cmd=cmd,
                fragment=fragment,
                mirror_to_stdout=False,
            )
            ret = self._runner.run(request)

            with lock:
                active -= 1
                finished += 1
                executed += 1
                if ret == 0:
                    succeeded += 1
                progress("Job terminated.")
            return ret

        failed = False
        with ThreadPoolExecutor(max_workers=self._options.jobs) as executor:
            futures = []
            for fragment in fragments:
                if stop.is_set():
                    break
                futures.append(executor.submit(job, fragment))
                time.sleep(self._options.sleep)

            for future in futures:
                ret = future.result()
                if ret is not None and ret != 0:
                    failed = True
                    if self._options.until:
                        stop.set()

        if failed:
            return EXIT_CODE_FAILED_FIRST if self._options.until else EXIT_CODE_JOB_FAILED
        return 0
