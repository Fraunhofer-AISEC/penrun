# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

"""Every run reports where its artifacts went, once, when the work is done.

The directory that gets named differs per mode - the run dir itself for a
normal run, the shared run-{timestamp} dir for a batch, under either batch
template - so each layout is pinned here.
"""

from pathlib import Path

import pytest

from penrun import api
from penrun.config import Config

PREFIX = "Artifacts directory: "


def _options(
    tmp_path: Path,
    *,
    tag: str = "",
    timeout: float | None = None,
    artifacts_dir: Path | None = None,
) -> api.RunOptions:
    return api.RunOptions(
        config=Config(artifacts_base=str(tmp_path)),
        tag=tag,
        timeout=timeout,
        artifacts_dir=artifacts_dir,
    )


def _reported(capsys: pytest.CaptureFixture[str]) -> list[Path]:
    return [
        Path(line.removeprefix(PREFIX))
        for line in capsys.readouterr().err.splitlines()
        if line.startswith(PREFIX)
    ]


def test_normal_run_reports_its_own_run_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert api.run(["true"], _options(tmp_path)) == 0

    (run_dir,) = (tmp_path / "true").glob("run-*")
    assert _reported(capsys) == [run_dir]


def test_a_failing_command_still_reports_its_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert api.run(["false"], _options(tmp_path)) == 1

    (run_dir,) = (tmp_path / "false").glob("run-*")
    assert _reported(capsys) == [run_dir]


def test_a_timed_out_command_still_reports_its_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The timeout propagates as an exception; the notice is in a finally, so
    the reader still learns where the partial log lives."""
    with pytest.raises(TimeoutError):
        api.run(["sleep", "5"], _options(tmp_path, timeout=0.2))

    (run_dir,) = (tmp_path / "sleep").glob("run-*")
    assert _reported(capsys) == [run_dir]


def test_normal_run_honours_an_artifacts_dir_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    explicit = tmp_path / "somewhere"

    assert api.run(["true"], _options(tmp_path, artifacts_dir=explicit)) == 0

    assert _reported(capsys) == [explicit]


def test_batch_reports_the_shared_run_dir_once_not_once_per_job(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Default batch template: {base}/run-{timestamp}/{jobname}, so the shared
    root is the run dir the job dirs sit in - reported once, not per job."""
    batch = api.Batch(
        executable="true",
        jobs=[api.BatchJob(args=[], dirname=f"job-{i}") for i in range(3)],
    )

    assert api.run_batched(batch, _options(tmp_path)) == 0

    (run_dir,) = tmp_path.glob("run-*")
    assert _reported(capsys) == [run_dir]
    assert (run_dir / "job-0").is_dir()


def test_grouped_batch_reports_the_run_dir_below_the_script_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """group_by_executable nests jobs one level deeper
    ({base}/{scriptname}/run-{timestamp}/{jobname}); the reported dir has to
    follow, or it would name the wrong level."""
    batch = api.Batch(
        executable="/usr/bin/true",
        executable_name="mytool",
        jobs=[api.BatchJob(args=[], dirname="job-a")],
    )

    assert api.run_batched(batch, _options(tmp_path), group_by_executable=True) == 0

    (run_dir,) = (tmp_path / "mytool").glob("run-*")
    assert _reported(capsys) == [run_dir]


def test_tagged_batch_reports_the_dir_the_jobs_actually_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = api.Batch(
        executable="/usr/bin/true",
        executable_name="mytool",
        jobs=[api.BatchJob(args=[], dirname="job-a")],
    )

    rc = api.run_batched(batch, _options(tmp_path, tag="mytag"), group_by_executable=True)

    assert rc == 0
    (reported,) = _reported(capsys)
    assert reported.is_dir()
    assert (reported / "job-a").is_dir()
    assert reported.parent.name == "mytool-mytag"


def test_a_batch_that_fails_still_reports_its_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = api.Batch(executable="false", jobs=[api.BatchJob(args=[], dirname="job-a")])

    assert api.run_batched(batch, _options(tmp_path)) != 0

    (run_dir,) = tmp_path.glob("run-*")
    assert _reported(capsys) == [run_dir]


def test_an_empty_batch_reports_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Nothing ran, so no directory was created - naming one would point at a
    path that does not exist."""
    assert api.run_batched(api.Batch(executable="true", jobs=[]), _options(tmp_path)) == 0

    assert _reported(capsys) == []
    assert list(tmp_path.iterdir()) == []
