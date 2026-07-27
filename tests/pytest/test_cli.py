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


def test_read_invocation_data_plain_lines_become_their_own_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("true\nfalse\n"))

    data = cli._read_invocation_data(_ns())

    assert [item.arg0 for item in data.inputs] == ["true", "false"]
    assert [item.values for item in data.inputs] == [[], []]
    # No -N: dirname is left for the fallback (each job's own arg0's name).
    assert [item.dirname for item in data.inputs] == [None, None]
    assert data.arg0 == "true"


def test_read_invocation_data_applies_the_template_to_every_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a\nb\n"))

    data = cli._read_invocation_data(_ns(template="echo {1}"))

    assert [item.arg0 for item in data.inputs] == ["echo", "echo"]
    assert [item.values for item in data.inputs] == [["a"], ["b"]]
    # Every item already carries its own fully-resolved arg0/values, so
    # InvocationData.arg0 is just an unused fallback and argv stays empty
    # (a shared argv would get double-applied on top of item.values).
    assert data.arg0 == "echo"
    assert data.argv == []


def test_read_invocation_data_name_by_fragment_uses_the_raw_line_as_dirname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a/b\n"))

    data = cli._read_invocation_data(_ns(template="echo {1}", name_by_fragment=True))

    assert data.inputs[0].dirname == "a_b"


def test_read_invocation_data_skips_blank_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("true\n\n  \nfalse\n"))

    data = cli._read_invocation_data(_ns())

    assert [item.arg0 for item in data.inputs] == ["true", "false"]


def test_read_invocation_data_skips_unparseable_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO('echo "unterminated\ntrue\n'))

    data = cli._read_invocation_data(_ns())

    assert [item.arg0 for item in data.inputs] == ["true"]


def test_read_json_lines_builds_input_items_verbatim() -> None:
    lines = [
        '{"arg0": "echo", "values": ["alpha"], "dirname": "alpha"}',
        '{"arg0": "echo", "values": ["beta"], "dirname": "beta"}',
    ]

    inputs = cli._read_json_lines(lines)

    assert [item.arg0 for item in inputs] == ["echo", "echo"]
    assert [item.values for item in inputs] == [["alpha"], ["beta"]]
    assert [item.dirname for item in inputs] == ["alpha", "beta"]


def test_read_json_lines_dirname_is_optional() -> None:
    inputs = cli._read_json_lines(['{"arg0": "true", "values": []}'])

    assert inputs[0].dirname is None


@pytest.mark.parametrize(
    "line",
    [
        "not json",
        "{}",
        '{"values": ["echo"]}',
        '{"arg0": "echo"}',
        '{"arg0": "echo", "values": "not-a-list"}',
    ],
)
def test_read_json_lines_skips_invalid_items_and_logs(line: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli._read_json_lines([line]) == []
    assert "invalid batch item" in capsys.readouterr().err


def test_read_invocation_data_json_input_bypasses_the_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO('{"arg0": "echo", "values": ["hi"], "dirname": "greeting"}\n'),
    )

    data = cli._read_invocation_data(_ns(json_input=True))

    assert [item.arg0 for item in data.inputs] == ["echo"]
    assert [item.values for item in data.inputs] == [["hi"]]
    assert [item.dirname for item in data.inputs] == ["greeting"]
    assert data.arg0 == "echo"
    assert data.argv == []
