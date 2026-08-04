# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

"""Ctrl-C stops a batch instead of being absorbed by it.

_pump used to swallow KeyboardInterrupt, so a sequential batch ran every
remaining job to completion and exited 0; the parallel path additionally
waited for the whole queue inside ThreadPoolExecutor.__exit__, where a second
Ctrl-C surfaced as a traceback.
"""

import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from penrun import process
from penrun.batch import BatchItem, BatchRunner, ScheduleOptions
from penrun.config import Config
from penrun.process import terminate_running
from penrun.runner import Runner, RunRequest


class _InterruptingRunner(Runner):
    """Raises KeyboardInterrupt from the nth job, standing in for a Ctrl-C
    delivered while that job was the one running.

    In the parallel path the interrupt starts in a worker thread, but
    concurrent.futures captures BaseException and re-raises it from
    Future.result() - i.e. in the main thread, exactly where a real SIGINT
    lands.
    """

    def __init__(self, config: Config, interrupt_on: int) -> None:
        super().__init__(config)
        self.calls = 0
        self._interrupt_on = interrupt_on

    def run(self, request: RunRequest) -> int:
        self.calls += 1
        if self.calls == self._interrupt_on:
            raise KeyboardInterrupt
        return super().run(request)


def _items(n: int) -> list[BatchItem]:
    return [BatchItem(cmd=["true"], dirname=f"job-{i}") for i in range(n)]


def _run_dir(tmp_path: Path) -> Path:
    (run_dir,) = tmp_path.glob("run-*")
    return run_dir


def test_sequential_batch_stops_at_the_interrupt(tmp_path: Path) -> None:
    runner = _InterruptingRunner(Config(artifacts_base=str(tmp_path)), interrupt_on=2)
    batch = BatchRunner(runner, ScheduleOptions(), RunRequest(cmd=[]))

    with pytest.raises(KeyboardInterrupt):
        batch.run(_items(3))

    # Job 3 was never even started, and the interrupt reached the caller
    # rather than being absorbed into a "successful" batch.
    assert runner.calls == 2
    assert (_run_dir(tmp_path) / "job-0").is_dir()
    assert not (_run_dir(tmp_path) / "job-2").exists()


def test_parallel_batch_does_not_start_queued_jobs_after_an_interrupt(tmp_path: Path) -> None:
    runner = _InterruptingRunner(Config(artifacts_base=str(tmp_path)), interrupt_on=2)
    batch = BatchRunner(runner, ScheduleOptions(max_workers=1), RunRequest(cmd=[]))

    with pytest.raises(KeyboardInterrupt):
        batch.run(_items(3))

    assert runner.calls == 2
    assert (_run_dir(tmp_path) / "job-0").is_dir()
    assert not (_run_dir(tmp_path) / "job-2").exists()


def test_an_interrupted_job_is_recorded_as_such_in_meta(tmp_path: Path) -> None:
    """The interrupted job still gets a META.json, with its exit code unknown
    - the same shape a timeout produces."""
    runner = Runner(Config(artifacts_base=str(tmp_path)))
    request = RunRequest(cmd=["sleep", "5"], timeout=0.2)

    with pytest.raises(TimeoutError):
        runner.run(request)

    (run_dir,) = (tmp_path / "sleep").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["exit_code"] is None
    assert meta["error"]


def test_terminate_running_kills_a_child_that_ignores_sigint(tmp_path: Path) -> None:
    """The second-Ctrl-C escape hatch: a child that blocks or ignores SIGINT
    would otherwise keep a worker thread - and the interpreter's exit -
    waiting forever."""
    proc = subprocess.Popen(["sleep", "30"])
    with process._running_lock:
        process._running.add(proc)
    try:
        assert terminate_running() == 1
        assert proc.wait(timeout=5) != 0
    finally:
        with process._running_lock:
            process._running.discard(proc)
        if proc.poll() is None:  # pragma: no cover - only on an unexpected miss
            proc.kill()


def test_terminate_running_is_a_noop_without_children() -> None:
    assert terminate_running() == 0


def test_a_real_sigint_stops_a_batch_promptly(tmp_path: Path) -> None:
    """End to end, with an actual signal to the process group - the shape of
    a terminal Ctrl-C, which is what the unit tests above stand in for."""
    proc = subprocess.Popen(
        ["penrun", "-B", str(tmp_path), "-b"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    assert proc.stdin is not None
    proc.stdin.write("sleep 3\n" * 3)
    proc.stdin.close()

    start = time.monotonic()
    time.sleep(1.0)
    os.killpg(proc.pid, signal.SIGINT)
    out = proc.stdout.read() if proc.stdout else ""
    rc = proc.wait()
    elapsed = time.monotonic() - start

    assert rc == 128 + signal.SIGINT
    assert "Traceback" not in out
    # Three 3s jobs would take ~9s if the interrupt were absorbed.
    assert elapsed < 6.0
