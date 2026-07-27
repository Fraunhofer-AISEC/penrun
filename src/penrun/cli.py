# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import argparse
import os
import shlex
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from penrun import api
from penrun import config as config_mod
from penrun.api import BatchOptions, InputItem, InvocationData, RunOptions
from penrun.config import Config
from penrun.exceptions import PenrunError, UsageError
from penrun.output import log

_SHORT_FLAG_LEN = len("-x")


@dataclass(frozen=True, slots=True)
class _OptionSpec:
    short: str
    long: str
    dest: str
    takes_value: bool
    help: str
    type: type = str
    default: object = None


OPTIONS: tuple[_OptionSpec, ...] = (
    _OptionSpec(
        "-S", "--sleep", "sleep", True, "Sleep this time between jobs (batch mode)", type=float, default=0.0
    ),
    _OptionSpec(
        "-T", "--template", "template", True, "A command template; {1} is the input line, may repeat"
    ),
    _OptionSpec("-b", "--batch", "batch", False, "Batched mode: read commands from stdin", default=False),
    _OptionSpec("-B", "--base-dir", "base", True, "Use BASE as the penrun-artifacts base dir"),
    _OptionSpec("-c", "--config", "config", True, "Use this config file exclusively"),
    _OptionSpec("-d", "--artifacts-dir", "dir", True, "Use artifactsdir DIR"),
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
        "-N",
        "--name-by-arg",
        "name_by_fragment",
        False,
        "Batch mode: name each job's directory after its input line/argument instead of the program name",
        default=False,
    ),
    _OptionSpec("-t", "--tag", "tag", True, "Add a tag to this run", default=""),
    _OptionSpec("-u", "--until", "until", False, "In batch mode: stop after the first error", default=False),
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
        if len(tok) > _SHORT_FLAG_LEN and tok[0] == "-" and tok[1] != "-" and tok[:2] in value_flags:
            i += 1  # value is attached, e.g. -tfoo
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


def _resolve_config(explicit: str | None) -> Config:
    if explicit:
        if explicit != "/dev/null" and not Path(explicit).is_file():
            raise PenrunError("config does not exist")
        for key, value in config_mod.find_config_paths().items():
            os.environ[key] = str(value)
        if explicit == "/dev/null":
            return Config()
        return config_mod.load_config(Path(explicit))

    paths = config_mod.find_config_paths()
    for key, value in paths.items():
        os.environ[key] = str(value)
    chosen = config_mod.select_config_path(paths)
    return config_mod.load_config(chosen) if chosen else Config()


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


def _read_invocation_data(ns: argparse.Namespace) -> InvocationData:
    fragments = [line for line in sys.stdin.read().splitlines() if line.strip()]

    inputs: list[InputItem] = []
    for fragment in fragments:
        cmd = _build_cmd(ns.template, fragment)
        if cmd is None:
            continue
        dirname = _sanitize_dirname(fragment) if ns.name_by_fragment else Path(cmd[0]).stem
        inputs.append(InputItem(values=cmd, dirname=dirname))

    if ns.template:
        arg0, *argv = shlex.split(ns.template)
    elif inputs:
        arg0, *argv = inputs[0].values
    else:
        arg0, argv = "", []

    return InvocationData(arg0=arg0, arg0_name=None, argv=argv, inputs=inputs)


def _run(ns: argparse.Namespace, command: list[str]) -> int:
    config = _resolve_config(ns.config)
    options = RunOptions(
        config=config,
        tag=ns.tag,
        artifactsdir_override=Path(ns.dir) if ns.dir else None,
        base_override=Path(ns.base) if ns.base else None,
        chdir=ns.chdir,
    )

    if ns.batch:
        data = _read_invocation_data(ns)
        os.environ["PENRUN_BATCH_MODE"] = "1"
        batch = BatchOptions(jobs=ns.jobs, sleep=ns.sleep, until=ns.until)
        return api.run_batched(data, options, named_jobs=ns.name_by_fragment, batch=batch)

    if not command:
        raise UsageError("no command specified")

    return api.run(command, options)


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
        return _run(namespace, command)
    except PenrunError as e:
        log(f"error: {e}")
        return e.exit_code
    except KeyboardInterrupt:
        return 128 + signal.SIGINT
