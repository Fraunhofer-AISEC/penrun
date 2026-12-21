# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import argparse
import json
import os
import shlex
import signal
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from penrun import api
from penrun import config as config_mod
from penrun.api import Batch, BatchJob, RunOptions
from penrun.batch import ScheduleOptions
from penrun.constants import EXIT_CODE_EX_SOFTWARE
from penrun.exceptions import PenrunError, UsageError
from penrun.output import log

_SHORT_FLAG_LEN = len("-x")


def _seconds(value: str) -> float:
    seconds = float(value)
    if not 0 <= seconds <= threading.TIMEOUT_MAX:
        raise argparse.ArgumentTypeError(f"not a valid number of seconds: {value}")
    return seconds


@dataclass(frozen=True, slots=True)
class _OptionSpec:
    short: str
    long: str
    dest: str
    takes_value: bool
    help: str
    type: Callable[[str], object] = str
    default: object = None


OPTIONS: tuple[_OptionSpec, ...] = (
    _OptionSpec(
        "-S",
        "--sleep",
        "sleep",
        True,
        "Sleep this time between jobs (batch mode)",
        type=_seconds,
        default=0.0,
    ),
    _OptionSpec(
        "-T", "--template", "template", True, "A command template; {1} is the input line, may repeat"
    ),
    _OptionSpec("-b", "--batch", "batch", False, "Batched mode: read commands from stdin", default=False),
    _OptionSpec("-B", "--base-dir", "base", True, "Use BASE as the penrun-artifacts base dir"),
    _OptionSpec("-c", "--config", "config", True, "Use this config file exclusively"),
    _OptionSpec("-d", "--artifacts-dir", "dir", True, "Use artifactsdir DIR (not in batch mode)"),
    _OptionSpec(
        "-e",
        "--include-env",
        "include_env",
        False,
        "Include the process environment in META.json",
        default=False,
    ),
    _OptionSpec(
        "-C",
        "--chdir",
        "chdir",
        False,
        "Run COMMAND with its cwd set to the artifacts dir",
        default=False,
    ),
    _OptionSpec(
        "-j",
        "--jobs",
        "jobs",
        True,
        "Process this many jobs at a time (batch mode)",
        type=int,
        default=1,
    ),
    _OptionSpec(
        "-J",
        "--json",
        "json_input",
        False,
        'Batch mode: read newline-delimited JSON objects ({"executable": "...", "args": [...],'
        ' "dirname": "..."}) instead of plain command lines; incompatible with -T',
        default=False,
    ),
    _OptionSpec(
        "-N",
        "--name-by-arg",
        "name_by_fragment",
        False,
        "Batch mode: name each job's directory after its input line/argument instead of the program name",
        default=False,
    ),
    _OptionSpec("-t", "--tag", "tag", True, "Add a tag to this run", default=""),
    _OptionSpec("-u", "--until", "until", False, "In batch mode: stop after the first error", default=False),
    _OptionSpec(
        "-w",
        "--timeout",
        "timeout",
        True,
        "Kill COMMAND and raise a TimeoutError if it runs longer than this many seconds",
        type=_seconds,
    ),
)


# Splits argv into penrun's own option tokens and the trailing COMMAND,
# stopping at the first token that isn't (part of) one of our own options
# - like POSIX getopt(3)/bash's `getopts`, so `penrun -t foo ls -la` passes
# `-la` through to `ls` untouched. argparse alone can't express this (it
# permutes options and positionals freely), so this pre-scan hands it only
# the option tokens.
def _split_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    value_flags = {opt.short for opt in OPTIONS if opt.takes_value} | {
        opt.long for opt in OPTIONS if opt.takes_value
    }
    bool_flags = (
        {opt.short for opt in OPTIONS if not opt.takes_value}
        | {opt.long for opt in OPTIONS if not opt.takes_value}
        | {"-h", "--help"}
    )

    i = 0
    n = len(argv)
    while i < n:
        tok = argv[i]

        if tok == "--":
            return argv[:i], argv[i + 1 :]
        if tok in bool_flags:
            i += 1
            continue
        if tok in value_flags:
            i += 2 if i + 1 < n else 1
            continue
        if tok.startswith("--") and tok.partition("=")[0] in value_flags:
            i += 1  # value is attached, e.g. --tag=foo
            continue
        if len(tok) > _SHORT_FLAG_LEN and tok[0] == "-" and tok[1] != "-":
            # Bundled short flags, e.g. -bN. The first one that takes a value
            # ends the bundle: the rest is its value (-tfoo, -bj2), or the
            # next token is (-bj 2).
            rest = tok[1:].lstrip("".join(flag[1] for flag in bool_flags if len(flag) == _SHORT_FLAG_LEN))
            if not rest:
                i += 1
                continue
            if f"-{rest[0]}" in value_flags:
                i += 1 if len(rest) > 1 or i + 1 == n else 2
                continue

        break

    return argv[:i], argv[i:]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run COMMAND inside a well-defined, timestamped artifacts directory.",
    )
    for opt in OPTIONS:
        if opt.takes_value:
            parser.add_argument(
                opt.short,
                opt.long,
                dest=opt.dest,
                type=opt.type,
                default=opt.default,
                help=opt.help,
            )
        else:
            parser.add_argument(
                opt.short,
                opt.long,
                dest=opt.dest,
                action="store_true",
                default=opt.default,
                help=opt.help,
            )
    return parser


def _sanitize_dirname(name: str) -> str:
    name = name.strip().replace(os.sep, "_")
    if os.altsep:
        name = name.replace(os.altsep, "_")
    return name if name and name not in {".", ".."} else "job"


# The classic -T/{1} template feature: turns one raw stdin line into a full
# command, either by substituting it into the template (which may repeat
# {1} anywhere) or, without a template, by treating the line as a command
# of its own.
def _build_cmd(template: str | None, fragment: str) -> list[str] | None:
    cmd_str = template.replace("{1}", fragment) if template else fragment
    try:
        cmd = shlex.split(cmd_str)
    except ValueError as e:
        log(f"error: invalid command '{cmd_str}': {e}")
        return None
    return cmd or None


def _read_text_lines(ns: argparse.Namespace, lines: list[str]) -> list[BatchJob]:
    jobs: list[BatchJob] = []
    for fragment in lines:
        cmd = _build_cmd(ns.template, fragment)
        if cmd is None:
            continue
        dirname = _sanitize_dirname(fragment) if ns.name_by_fragment else None
        jobs.append(BatchJob(args=cmd[1:], dirname=dirname, executable=cmd[0]))
    return jobs


# The -J/--json batch input format: each line is a JSON object that already
# is a BatchJob in disguise, so - unlike the classic {1}/-T template - it
# skips any command-building step entirely and is handed to run_batched()
# close to verbatim. "executable" is required here (there's no shared -T/
# shared_args to fall back to), "dirname" is optional like everywhere else.
def _read_json_lines(lines: list[str]) -> list[BatchJob]:
    jobs: list[BatchJob] = []
    for line in lines:
        try:
            obj = json.loads(line)
            if not isinstance(obj["args"], list):
                raise TypeError("'args' must be a list")
            executable = str(obj["executable"])
            args = [str(v) for v in obj["args"]]
            dirname = _sanitize_dirname(str(obj["dirname"])) if obj.get("dirname") is not None else None
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            log(f"error: invalid batch item '{line}': {e}")
            continue
        jobs.append(BatchJob(args=args, dirname=dirname, executable=executable))
    return jobs


def _template_executable(template: str) -> str:
    try:
        return shlex.split(template)[0]
    except (IndexError, ValueError) as e:
        raise UsageError(f"invalid template '{template}': {e}") from e


def _read_batch(ns: argparse.Namespace) -> Batch:
    lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
    jobs = _read_json_lines(lines) if ns.json_input else _read_text_lines(ns, lines)

    # Every BatchJob built above already carries its own executable and
    # complete args, so Batch.executable is only a fallback that never
    # actually applies here - and shared_args (a *shared* prefix) must stay
    # empty, or it'd get prepended on top of args that are already resolved.
    if not ns.json_input and ns.template:
        executable = _template_executable(ns.template)
    elif jobs and jobs[0].executable is not None:
        executable = jobs[0].executable
    else:
        executable = ""

    return Batch(executable=executable, jobs=jobs)


def _run(ns: argparse.Namespace, command: list[str]) -> int:
    config = config_mod.resolve_config(ns.config)
    options = RunOptions(
        config=config,
        tag=ns.tag,
        artifacts_dir=Path(ns.dir) if ns.dir else None,
        artifacts_base=Path(ns.base) if ns.base else None,
        chdir=ns.chdir,
        include_env=ns.include_env,
        timeout=ns.timeout,
    )

    if ns.batch:
        if command:
            raise UsageError("-b reads the commands from stdin, it can't be combined with a command")
        if ns.dir:
            raise UsageError("-b can't be combined with -d, the jobs would overwrite each other's artifacts")
        if ns.json_input and ns.template:
            raise UsageError("-J can't be combined with -T")
        batch = _read_batch(ns)
        os.environ["PENRUN_BATCH_MODE"] = "1"
        schedule = ScheduleOptions(max_workers=ns.jobs, sleep=ns.sleep, fail_fast=ns.until)
        return api.run_batched(batch, options, group_by_executable=ns.name_by_fragment, schedule=schedule)

    if not command:
        raise UsageError("no command specified")

    return api.run(command, options)


# A reader that went away (`penrun ... | head`) leaves unwritten output in
# the stream's buffer. The interpreter would fail to flush it on exit and
# replace our exit code with 120, so point the fd at /dev/null in that case.
def _discard_broken_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.flush()
        except OSError:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, stream.fileno())
            os.close(devnull)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    own_args, command = _split_argv(argv)

    parser = _build_parser()
    try:
        namespace = parser.parse_args(own_args)
    except SystemExit as e:
        # argparse handles -h/--help and its own usage errors by printing
        # and calling sys.exit() directly; translate that into a normal
        # return so main() never exits the process itself.
        return int(e.code) if isinstance(e.code, int) else 0

    try:
        exit_code = _run(namespace, command)
        # subprocess reports death by signal n as -n; exit like a shell would.
        return exit_code if exit_code >= 0 else 128 - exit_code
    except PenrunError as e:
        log(f"error: {e}")
        return e.exit_code
    except OSError as e:  # includes TimeoutError
        log(f"error: {e}")
        return EXIT_CODE_EX_SOFTWARE
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
    finally:
        _discard_broken_streams()
