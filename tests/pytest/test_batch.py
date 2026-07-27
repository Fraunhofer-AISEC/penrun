# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

from penrun.batch import BatchItem, BatchRunner, ScheduleOptions
from penrun.config import Config
from penrun.constants import EXIT_CODE_FAILED_FIRST, EXIT_CODE_JOB_FAILED
from penrun.runner import Runner, RunRequest


def _run_batch(tmp_path: Path, items: list[BatchItem], options: ScheduleOptions | None = None) -> int:
    runner = Runner(Config(artifacts_base=str(tmp_path)))
    return BatchRunner(runner, options or ScheduleOptions(), RunRequest(cmd=[])).run(items)


def _run_dir(tmp_path: Path) -> Path:
    (run_dir,) = tmp_path.glob("run-*")
    return run_dir


def test_empty_batch_succeeds_without_running_anything(tmp_path: Path) -> None:
    assert _run_batch(tmp_path, []) == 0
    assert list(tmp_path.iterdir()) == []


def test_every_item_runs_under_its_own_dirname(tmp_path: Path) -> None:
    items = [
        BatchItem(cmd=["true"], dirname="job-a"),
        BatchItem(cmd=["true"], dirname="job-b"),
    ]

    assert _run_batch(tmp_path, items) == 0

    run_dir = _run_dir(tmp_path)
    assert (run_dir / "job-a").is_dir()
    assert (run_dir / "job-b").is_dir()


def test_a_failing_job_does_not_stop_the_rest(tmp_path: Path) -> None:
    items = [
        BatchItem(cmd=["false"], dirname="job-a"),
        BatchItem(cmd=["true"], dirname="job-b"),
    ]

    assert _run_batch(tmp_path, items) == EXIT_CODE_JOB_FAILED

    run_dir = _run_dir(tmp_path)
    assert (run_dir / "job-a").is_dir()
    assert (run_dir / "job-b").is_dir()


def test_until_stops_scheduling_after_the_first_failure(tmp_path: Path) -> None:
    items = [
        BatchItem(cmd=["false"], dirname="job-a"),
        BatchItem(cmd=["true"], dirname="job-b"),
    ]

    rc = _run_batch(tmp_path, items, ScheduleOptions(fail_fast=True))

    assert rc == EXIT_CODE_FAILED_FIRST
    run_dir = _run_dir(tmp_path)
    assert (run_dir / "job-a").is_dir()
    assert not (run_dir / "job-b").is_dir()


def test_parallel_jobs_all_run_regardless_of_order(tmp_path: Path) -> None:
    items = [BatchItem(cmd=["true"], dirname=f"job-{i}") for i in range(5)]

    rc = _run_batch(tmp_path, items, ScheduleOptions(max_workers=5))

    assert rc == 0
    run_dir = _run_dir(tmp_path)
    assert {p.name for p in run_dir.iterdir()} == {f"job-{i}" for i in range(5)}


def test_parallel_batch_aggregates_failures(tmp_path: Path) -> None:
    items = [
        BatchItem(cmd=["true"], dirname="job-a"),
        BatchItem(cmd=["false"], dirname="job-b"),
    ]

    rc = _run_batch(tmp_path, items, ScheduleOptions(max_workers=2))

    assert rc == EXIT_CODE_JOB_FAILED


def test_a_missing_dirname_falls_back_to_the_executables_name(tmp_path: Path) -> None:
    items = [BatchItem(cmd=["true"])]

    assert _run_batch(tmp_path, items) == 0

    run_dir = _run_dir(tmp_path)
    assert (run_dir / "true").is_dir()
