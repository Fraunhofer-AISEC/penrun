# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import argparse
import io

import pytest

from penrun import cli


def test_split_argv_stops_at_the_first_non_option_token() -> None:
    own, command = cli._split_argv(["-t", "foo", "ls", "-la"])
    assert own == ["-t", "foo"]
    assert command == ["ls", "-la"]


def test_split_argv_double_dash_ends_option_parsing() -> None:
    own, command = cli._split_argv(["-b", "--", "-N"])
    assert own == ["-b"]
    assert command == ["-N"]


def test_split_argv_attached_short_option_value() -> None:
    own, command = cli._split_argv(["-tfoo", "ls"])
    assert own == ["-tfoo"]
    assert command == ["ls"]


def test_split_argv_attached_long_option_value() -> None:
    own, command = cli._split_argv(["--tag=foo", "ls"])
    assert own == ["--tag=foo"]
    assert command == ["ls"]


def test_split_argv_without_any_command() -> None:
    own, command = cli._split_argv(["-b"])
    assert own == ["-b"]
    assert command == []


def test_build_cmd_without_template_shlex_splits_the_line() -> None:
    assert cli._build_cmd(None, "echo hi") == ["echo", "hi"]


def test_build_cmd_substitutes_every_occurrence_of_the_placeholder() -> None:
    assert cli._build_cmd("echo {1} {1}", "hi") == ["echo", "hi", "hi"]


def test_build_cmd_returns_none_and_logs_on_invalid_shlex(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._build_cmd(None, 'echo "unterminated') is None
    assert "invalid command" in capsys.readouterr().err


def test_build_cmd_returns_none_for_a_blank_result() -> None:
    assert cli._build_cmd(None, "   ") is None


def test_sanitize_dirname_replaces_path_separators() -> None:
    assert cli._sanitize_dirname(" a/b ") == "a_b"


@pytest.mark.parametrize("name", [".", "..", "   "])
def test_sanitize_dirname_falls_back_to_job_for_reserved_names(name: str) -> None:
    assert cli._sanitize_dirname(name) == "job"


def _ns(
    *, template: str | None = None, name_by_fragment: bool = False, json_input: bool = False
) -> argparse.Namespace:
    return argparse.Namespace(template=template, name_by_fragment=name_by_fragment, json_input=json_input)


def test_read_batch_plain_lines_become_their_own_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("true\nfalse\n"))

    batch = cli._read_batch(_ns())

    assert [job.executable for job in batch.jobs] == ["true", "false"]
    assert [job.args for job in batch.jobs] == [[], []]
    # No -N: dirname is left for the fallback (each job's own executable's name).
    assert [job.dirname for job in batch.jobs] == [None, None]
    assert batch.executable == "true"


def test_read_batch_applies_the_template_to_every_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a\nb\n"))

    batch = cli._read_batch(_ns(template="echo {1}"))

    assert [job.executable for job in batch.jobs] == ["echo", "echo"]
    assert [job.args for job in batch.jobs] == [["a"], ["b"]]
    # Every job already carries its own fully-resolved executable/args, so
    # Batch.executable is just an unused fallback and shared_args stays
    # empty (shared_args would get double-applied on top of job.args).
    assert batch.executable == "echo"
    assert batch.shared_args == []


def test_read_batch_name_by_fragment_uses_the_raw_line_as_dirname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a/b\n"))

    batch = cli._read_batch(_ns(template="echo {1}", name_by_fragment=True))

    assert batch.jobs[0].dirname == "a_b"


def test_read_batch_skips_blank_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("true\n\n  \nfalse\n"))

    batch = cli._read_batch(_ns())

    assert [job.executable for job in batch.jobs] == ["true", "false"]


def test_read_batch_skips_unparseable_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO('echo "unterminated\ntrue\n'))

    batch = cli._read_batch(_ns())

    assert [job.executable for job in batch.jobs] == ["true"]


def test_read_json_lines_builds_batch_jobs_verbatim() -> None:
    lines = [
        '{"executable": "echo", "args": ["alpha"], "dirname": "alpha"}',
        '{"executable": "echo", "args": ["beta"], "dirname": "beta"}',
    ]

    jobs = cli._read_json_lines(lines)

    assert [job.executable for job in jobs] == ["echo", "echo"]
    assert [job.args for job in jobs] == [["alpha"], ["beta"]]
    assert [job.dirname for job in jobs] == ["alpha", "beta"]


def test_read_json_lines_dirname_is_optional() -> None:
    jobs = cli._read_json_lines(['{"executable": "true", "args": []}'])

    assert jobs[0].dirname is None


@pytest.mark.parametrize(
    "line",
    [
        "not json",
        "{}",
        '{"args": ["echo"]}',
        '{"executable": "echo"}',
        '{"executable": "echo", "args": "not-a-list"}',
    ],
)
def test_read_json_lines_skips_invalid_items_and_logs(line: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._read_json_lines([line]) == []
    assert "invalid batch item" in capsys.readouterr().err


def test_read_batch_json_input_bypasses_the_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO('{"executable": "echo", "args": ["hi"], "dirname": "greeting"}\n'),
    )

    batch = cli._read_batch(_ns(json_input=True))

    assert [job.executable for job in batch.jobs] == ["echo"]
    assert [job.args for job in batch.jobs] == [["hi"]]
    assert [job.dirname for job in batch.jobs] == ["greeting"]
    assert batch.executable == "echo"
    assert batch.shared_args == []
