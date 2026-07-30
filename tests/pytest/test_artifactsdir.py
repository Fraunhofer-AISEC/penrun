# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import json
import re
from pathlib import Path

import pytest

from penrun.artifacts import (
    ArtifactsDir,
    ArtifactsPlaceholders,
    RunResult,
    expand_args,
    now_iso,
    render_artifactsdir,
    timestamp_now,
    update_latest_symlink,
)
from penrun.exceptions import ConfigError


def _placeholders(**overrides: str) -> ArtifactsPlaceholders:
    defaults: dict[str, str] = {
        "base": "/base",
        "scriptname": "cmd",
        "tag": "",
        "fragment": "",
        "jobname": "cmd",
        "timestamp": "20260101-000000.000000",
    }
    defaults.update(overrides)
    return ArtifactsPlaceholders(**defaults)


def test_tagsuffix_is_empty_without_a_tag() -> None:
    assert _placeholders(tag="").tagsuffix == ""


def test_tagsuffix_is_dash_prefixed_with_a_tag() -> None:
    assert _placeholders(tag="staging").tagsuffix == "-staging"


def test_as_dict_includes_the_derived_tagsuffix() -> None:
    assert _placeholders(tag="staging").as_dict() == {
        "base": "/base",
        "scriptname": "cmd",
        "tag": "staging",
        "tagsuffix": "-staging",
        "fragment": "",
        "jobname": "cmd",
        "timestamp": "20260101-000000.000000",
    }


def test_render_artifactsdir_substitutes_known_placeholders() -> None:
    result = render_artifactsdir("{base}/{scriptname}{tagsuffix}/run-{timestamp}", _placeholders(tag="x"))
    assert result == Path("/base/cmd-x/run-20260101-000000.000000")


def test_render_artifactsdir_rejects_unknown_placeholders() -> None:
    with pytest.raises(ConfigError):
        render_artifactsdir("{base}/{nope}", _placeholders())


def test_expand_args_substitutes_placeholders_in_each_argument() -> None:
    result = expand_args(
        ["-v", "{artifacts}:{artifacts}:z", "--tag={tag}"],
        {"artifacts": "/run/here", "tag": "staging"},
    )
    assert result == ["-v", "/run/here:/run/here:z", "--tag=staging"]


def test_expand_args_leaves_arguments_without_placeholders_untouched() -> None:
    assert expand_args(["podman", "run", "--rm"], {}) == ["podman", "run", "--rm"]


def test_expand_args_double_braces_pass_through_as_literal_braces() -> None:
    assert expand_args(["jq", "{{a:1}}"], {}) == ["jq", "{a:1}"]


def test_expand_args_rejects_unknown_placeholders() -> None:
    with pytest.raises(ConfigError):
        expand_args(["{nope}"], {"artifacts": "/run/here"})


def test_expand_args_rejects_positional_placeholders() -> None:
    with pytest.raises(ConfigError):
        expand_args(["{0}"], {})


def test_timestamp_now_matches_the_documented_format() -> None:
    assert re.fullmatch(r"\d{8}-\d{6}\.\d{6}", timestamp_now())


def test_now_iso_is_an_isoformat_string_with_a_utc_offset() -> None:
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", now_iso())


def test_update_latest_symlink_points_at_a_relative_target(tmp_path: Path) -> None:
    target = tmp_path / "run-1"
    target.mkdir()
    link = tmp_path / "LATEST"

    update_latest_symlink(link, target)

    assert link.is_symlink()
    assert not link.readlink().is_absolute()
    assert link.resolve() == target.resolve()


def test_update_latest_symlink_replaces_an_existing_link(tmp_path: Path) -> None:
    first = tmp_path / "run-1"
    first.mkdir()
    second = tmp_path / "run-2"
    second.mkdir()
    link = tmp_path / "LATEST"

    update_latest_symlink(link, first)
    update_latest_symlink(link, second)

    assert link.resolve() == second.resolve()


def test_update_latest_symlink_creates_missing_parents(tmp_path: Path) -> None:
    target = tmp_path / "run-1"
    target.mkdir()
    link = tmp_path / "nested" / "deep" / "LATEST"

    update_latest_symlink(link, target)

    assert link.resolve() == target.resolve()


def test_artifactsdir_create_makes_the_directory(tmp_path: Path) -> None:
    path = tmp_path / "run-1"
    ArtifactsDir(path, tmp_path).create()

    assert path.is_dir()


def test_artifactsdir_output_path_is_output_zst_inside_the_run_dir(tmp_path: Path) -> None:
    assert ArtifactsDir(tmp_path, tmp_path).output_path() == tmp_path / "OUTPUT.zst"


def test_artifactsdir_write_meta_minimal(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(command=["true"], start_time="start", end_time="end", exit_code=0)
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert meta == {"command": ["true"], "start_time": "start", "end_time": "end", "exit_code": 0}


def test_artifactsdir_write_meta_with_env(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(command=["true"], start_time="start", end_time="end", exit_code=1, env={"FOO": "bar"})
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert meta["env"] == {"FOO": "bar"}


def test_artifactsdir_write_meta_with_error(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(command=["true"], start_time="start", end_time="end", exit_code=None, error="boom")
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert meta["exit_code"] is None
    assert meta["error"] == "boom"


def test_artifactsdir_write_meta_omits_error_when_empty(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(command=["true"], start_time="start", end_time="end", exit_code=0, error="")
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert "error" not in meta


def test_artifactsdir_write_meta_omits_command_template_by_default(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(command=["true"], start_time="start", end_time="end", exit_code=0)
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert "command_template" not in meta


def test_artifactsdir_write_meta_includes_command_template_when_set(tmp_path: Path) -> None:
    ArtifactsDir(tmp_path, tmp_path).write_meta(
        RunResult(
            command=["podman", "-v", "/run/here:/run/here:z"],
            command_template=["podman", "-v", "{artifacts}:{artifacts}:z"],
            start_time="start",
            end_time="end",
            exit_code=0,
        )
    )

    meta = json.loads((tmp_path / "META.json").read_text())
    assert meta["command"] == ["podman", "-v", "/run/here:/run/here:z"]
    assert meta["command_template"] == ["podman", "-v", "{artifacts}:{artifacts}:z"]


def test_artifactsdir_update_latest_symlink_points_at_its_own_path(tmp_path: Path) -> None:
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()

    ArtifactsDir(run_dir, tmp_path).update_latest_symlink()

    assert (tmp_path / "LATEST").resolve() == run_dir.resolve()
