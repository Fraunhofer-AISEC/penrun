# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path

from penrun import api
from penrun.config import Config
from penrun.constants import EXIT_CODE_FAILED_FIRST, EXIT_CODE_JOB_FAILED


def _options(tmp_path: Path) -> api.RunOptions:
    return api.RunOptions(config=Config(artifacts_base=str(tmp_path)))


def test_run_executes_the_command_and_writes_artifacts(tmp_path: Path) -> None:
    rc = api.run(["true"], _options(tmp_path))

    assert rc == 0
    (run_dir,) = (tmp_path / "true").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["command"] == ["true"]
    assert meta["exit_code"] == 0
    assert (run_dir / "OUTPUT.zst").is_file()
    assert (tmp_path / "true" / "LATEST").resolve() == run_dir.resolve()


def test_run_returns_the_command_exit_code(tmp_path: Path) -> None:
    assert api.run(["false"], _options(tmp_path)) == 1


def test_run_batched_uses_each_items_dirname(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="true",
        inputs=[
            api.InputItem(values=[], dirname="job-a"),
            api.InputItem(values=[], dirname="job-b"),
        ],
    )

    rc = api.run_batched(data, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    assert (run_dir / "job-a").is_dir()
    assert (run_dir / "job-b").is_dir()


def test_run_batched_shares_arg0_and_argv_across_jobs(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="echo",
        argv=["-n"],
        inputs=[
            api.InputItem(values=["alpha"], dirname="job-a"),
            api.InputItem(values=["beta"], dirname="job-b"),
        ],
    )

    rc = api.run_batched(data, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    meta_a = json.loads((run_dir / "job-a" / "META.json").read_text())
    meta_b = json.loads((run_dir / "job-b" / "META.json").read_text())
    assert meta_a["command"] == ["echo", "-n", "alpha"]
    assert meta_b["command"] == ["echo", "-n", "beta"]


def test_run_batched_per_item_arg0_overrides_the_shared_default(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="true",
        inputs=[
            api.InputItem(values=[], dirname="job-a"),
            api.InputItem(values=[], dirname="job-b", arg0="false"),
        ],
    )

    rc = api.run_batched(data, _options(tmp_path))

    assert rc == EXIT_CODE_JOB_FAILED
    (run_dir,) = tmp_path.glob("run-*")
    meta_a = json.loads((run_dir / "job-a" / "META.json").read_text())
    meta_b = json.loads((run_dir / "job-b" / "META.json").read_text())
    assert meta_a["command"] == ["true"]
    assert meta_b["command"] == ["false"]


def test_run_batched_missing_dirname_falls_back_to_the_arg0_name(tmp_path: Path) -> None:
    data = api.InvocationData(arg0="/usr/bin/true", inputs=[api.InputItem(values=[])])

    rc = api.run_batched(data, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    assert (run_dir / "true").is_dir()


def test_run_batched_named_jobs_nests_under_arg0_name(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="/usr/bin/true",
        arg0_name="mytool",
        inputs=[api.InputItem(values=[], dirname="job-a")],
    )

    rc = api.run_batched(data, _options(tmp_path), named_jobs=True)

    assert rc == 0
    (run_dir,) = (tmp_path / "mytool").glob("run-*")
    assert (run_dir / "job-a").is_dir()


def test_run_batched_aggregates_job_failures(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="true",
        inputs=[
            api.InputItem(values=[], dirname="job-a"),
            api.InputItem(values=[], dirname="job-b", arg0="false"),
        ],
    )

    assert api.run_batched(data, _options(tmp_path)) == EXIT_CODE_JOB_FAILED


def test_run_batched_until_stops_after_the_first_failure(tmp_path: Path) -> None:
    data = api.InvocationData(
        arg0="false",
        inputs=[
            api.InputItem(values=[], dirname="job-a"),
            api.InputItem(values=[], dirname="job-b", arg0="true"),
        ],
    )

    rc = api.run_batched(data, _options(tmp_path), batch=api.BatchOptions(until=True))

    assert rc == EXIT_CODE_FAILED_FIRST
    (run_dir,) = tmp_path.glob("run-*")
    assert not (run_dir / "job-b").is_dir()
