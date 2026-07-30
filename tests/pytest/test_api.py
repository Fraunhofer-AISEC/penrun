# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path

import pytest

from penrun import api
from penrun.config import Config
from penrun.constants import EXIT_CODE_FAILED_FIRST, EXIT_CODE_JOB_FAILED
from penrun.exceptions import ConfigError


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


def test_run_timeout_raises_and_records_the_error_in_meta(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), timeout=0.2)

    with pytest.raises(TimeoutError):
        api.run(["sleep", "5"], options)

    (run_dir,) = (tmp_path / "sleep").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["exit_code"] is None
    assert "timed out" in meta["error"]


def test_run_without_a_timeout_is_unaffected(tmp_path: Path) -> None:
    rc = api.run(["true"], _options(tmp_path))

    assert rc == 0
    (run_dir,) = (tmp_path / "true").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert "error" not in meta


def test_run_scriptname_overrides_the_artifacts_directory_name(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), scriptname="hello")

    rc = api.run(["/usr/bin/true"], options)

    assert rc == 0
    (run_dir,) = (tmp_path / "hello").glob("run-*")
    assert not (tmp_path / "true").exists()
    assert (run_dir / "META.json").is_file()


def test_run_batched_executable_name_wins_over_options_scriptname(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="/usr/bin/true",
        executable_name="mytool",
        jobs=[api.BatchJob(args=[], dirname="job-a")],
    )
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), scriptname="other")

    rc = api.run_batched(batch, options, group_by_executable=True)

    assert rc == 0
    (run_dir,) = (tmp_path / "mytool").glob("run-*")
    assert (run_dir / "job-a").is_dir()


def test_run_batched_falls_back_to_options_scriptname_without_executable_name(tmp_path: Path) -> None:
    batch = api.Batch(executable="/usr/bin/true", jobs=[api.BatchJob(args=[], dirname="job-a")])
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), scriptname="other")

    rc = api.run_batched(batch, options, group_by_executable=True)

    assert rc == 0
    (run_dir,) = (tmp_path / "other").glob("run-*")
    assert (run_dir / "job-a").is_dir()


def test_run_batched_uses_each_jobs_dirname(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="true",
        jobs=[
            api.BatchJob(args=[], dirname="job-a"),
            api.BatchJob(args=[], dirname="job-b"),
        ],
    )

    rc = api.run_batched(batch, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    assert (run_dir / "job-a").is_dir()
    assert (run_dir / "job-b").is_dir()


def test_run_batched_shares_executable_and_shared_args_across_jobs(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="echo",
        shared_args=["-n"],
        jobs=[
            api.BatchJob(args=["alpha"], dirname="job-a"),
            api.BatchJob(args=["beta"], dirname="job-b"),
        ],
    )

    rc = api.run_batched(batch, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    meta_a = json.loads((run_dir / "job-a" / "META.json").read_text())
    meta_b = json.loads((run_dir / "job-b" / "META.json").read_text())
    assert meta_a["command"] == ["echo", "-n", "alpha"]
    assert meta_b["command"] == ["echo", "-n", "beta"]


def test_run_batched_per_job_executable_overrides_the_shared_default(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="true",
        jobs=[
            api.BatchJob(args=[], dirname="job-a"),
            api.BatchJob(args=[], dirname="job-b", executable="false"),
        ],
    )

    rc = api.run_batched(batch, _options(tmp_path))

    assert rc == EXIT_CODE_JOB_FAILED
    (run_dir,) = tmp_path.glob("run-*")
    meta_a = json.loads((run_dir / "job-a" / "META.json").read_text())
    meta_b = json.loads((run_dir / "job-b" / "META.json").read_text())
    assert meta_a["command"] == ["true"]
    assert meta_b["command"] == ["false"]


def test_run_batched_missing_dirname_falls_back_to_the_executables_name(tmp_path: Path) -> None:
    batch = api.Batch(executable="/usr/bin/true", jobs=[api.BatchJob(args=[])])

    rc = api.run_batched(batch, _options(tmp_path))

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    assert (run_dir / "true").is_dir()


def test_run_batched_group_by_executable_nests_under_executable_name(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="/usr/bin/true",
        executable_name="mytool",
        jobs=[api.BatchJob(args=[], dirname="job-a")],
    )

    rc = api.run_batched(batch, _options(tmp_path), group_by_executable=True)

    assert rc == 0
    (run_dir,) = (tmp_path / "mytool").glob("run-*")
    assert (run_dir / "job-a").is_dir()


def test_run_batched_aggregates_job_failures(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="true",
        jobs=[
            api.BatchJob(args=[], dirname="job-a"),
            api.BatchJob(args=[], dirname="job-b", executable="false"),
        ],
    )

    assert api.run_batched(batch, _options(tmp_path)) == EXIT_CODE_JOB_FAILED


def test_run_expands_artifacts_placeholder_when_opted_in(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), expand=True)

    rc = api.run(["echo", "{artifacts}"], options)

    assert rc == 0
    (run_dir,) = (tmp_path / "echo").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["command"] == ["echo", str(run_dir)]


def test_run_expands_template_placeholders_like_tag(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), tag="staging", expand=True)

    rc = api.run(["echo", "tag-{tag}"], options)

    assert rc == 0
    (run_dir,) = (tmp_path / "echo-staging").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["command"] == ["echo", "tag-staging"]


def test_run_without_expand_leaves_braces_untouched(tmp_path: Path) -> None:
    rc = api.run(["echo", "{nope}"], _options(tmp_path))

    assert rc == 0
    (run_dir,) = (tmp_path / "echo").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["command"] == ["echo", "{nope}"]


def test_run_expand_rejects_unknown_placeholders(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), expand=True)

    with pytest.raises(ConfigError):
        api.run(["echo", "{nope}"], options)


def test_run_meta_omits_command_template_when_expansion_changed_nothing(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), expand=True)

    rc = api.run(["echo", "literal"], options)

    assert rc == 0
    (run_dir,) = (tmp_path / "echo").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert "command_template" not in meta


def test_run_meta_records_command_template_when_expansion_changed_the_argv(tmp_path: Path) -> None:
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), expand=True)

    rc = api.run(["echo", "{artifacts}"], options)

    assert rc == 0
    (run_dir,) = (tmp_path / "echo").glob("run-*")
    meta = json.loads((run_dir / "META.json").read_text())
    assert meta["command_template"] == ["echo", "{artifacts}"]
    assert meta["command"] == ["echo", str(run_dir)]


def test_run_batched_expands_artifacts_placeholder_per_job(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="echo",
        jobs=[
            api.BatchJob(args=["{artifacts}"], dirname="job-a"),
            api.BatchJob(args=["{artifacts}"], dirname="job-b"),
        ],
    )
    options = api.RunOptions(config=Config(artifacts_base=str(tmp_path)), expand=True)

    rc = api.run_batched(batch, options)

    assert rc == 0
    (run_dir,) = tmp_path.glob("run-*")
    meta_a = json.loads((run_dir / "job-a" / "META.json").read_text())
    meta_b = json.loads((run_dir / "job-b" / "META.json").read_text())
    assert meta_a["command"] == ["echo", str(run_dir / "job-a")]
    assert meta_b["command"] == ["echo", str(run_dir / "job-b")]


def test_run_batched_fail_fast_stops_after_the_first_failure(tmp_path: Path) -> None:
    batch = api.Batch(
        executable="false",
        jobs=[
            api.BatchJob(args=[], dirname="job-a"),
            api.BatchJob(args=[], dirname="job-b", executable="true"),
        ],
    )

    rc = api.run_batched(batch, _options(tmp_path), schedule=api.ScheduleOptions(fail_fast=True))

    assert rc == EXIT_CODE_FAILED_FIRST
    (run_dir,) = tmp_path.glob("run-*")
    assert not (run_dir / "job-b").is_dir()
