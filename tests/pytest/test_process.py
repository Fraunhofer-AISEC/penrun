# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import os
import time
from pathlib import Path

import pytest

from penrun.exceptions import CommandNotFoundError
from penrun.process import PipelineSinks, run_pipeline


def _sinks(tmp_path: Path) -> PipelineSinks:
    return PipelineSinks(raw_out_path=tmp_path / "OUTPUT.zst", mirror_to_stdout=False)


def test_run_pipeline_returns_the_exit_code(tmp_path: Path) -> None:
    assert run_pipeline(["true"], dict(os.environ), _sinks(tmp_path)) == 0
    assert run_pipeline(["false"], dict(os.environ), _sinks(tmp_path)) == 1


def test_run_pipeline_raises_command_not_found(tmp_path: Path) -> None:
    with pytest.raises(CommandNotFoundError):
        run_pipeline(["this-command-does-not-exist-xyz"], dict(os.environ), _sinks(tmp_path))


def test_run_pipeline_without_a_timeout_runs_to_completion(tmp_path: Path) -> None:
    assert run_pipeline(["sleep", "0.1"], dict(os.environ), _sinks(tmp_path)) == 0


def test_run_pipeline_timeout_kills_the_process_and_raises(tmp_path: Path) -> None:
    sleep_duration = 5
    grace_period = 2  # well under sleep_duration, well over the 0.2s timeout below
    start = time.monotonic()

    with pytest.raises(TimeoutError, match="sleep 5"):
        run_pipeline(["sleep", str(sleep_duration)], dict(os.environ), _sinks(tmp_path), timeout=0.2)

    # The process must actually be killed, not just abandoned - otherwise
    # this would take ~5s instead of ~0.2s.
    assert time.monotonic() - start < grace_period


def test_run_pipeline_timeout_does_not_fire_before_the_deadline(tmp_path: Path) -> None:
    assert run_pipeline(["sleep", "0.1"], dict(os.environ), _sinks(tmp_path), timeout=5) == 0
