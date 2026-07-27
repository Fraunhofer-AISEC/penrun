<!--
SPDX-FileCopyrightText: AISEC Pentesting Team

SPDX-License-Identifier: CC0-1.0
-->

# penrun

This tool was initially rescued from the gallia [commit history](https://github.com/Fraunhofer-AISEC/gallia/commit/985664905b6ef352db6fdc895af2ac79492539da) and ported to Python.

`penrun` runs any command inside a well-defined, timestamped artifacts directory. Point it at a test,
scan, or anything else you invoke repeatedly, and every run gets its own directory with the command's
compressed output, its exit code, and the environment it ran in - so results are never overwritten and
old runs stay reproducible.

## Requirements

Python 3.14+, standard library only. No runtime dependencies.

## Installation

```console
$ pip install .
```

This registers a `penrun` console script. Without installing, `uv run penrun` works straight out of a
checkout (used by the test suite and examples below).

## Quick start: normal mode

Run any command; `penrun` creates `penrun-artifacts/<command>/run-<timestamp>/` for it:

```console
$ penrun ls -lah
$ tree penrun-artifacts/ls
penrun-artifacts/ls
├── LATEST -> run-20260723-101334.123456
└── run-20260723-101334.123456
    ├── META.json  # command, start/end time, exit code, and (with -e) the environment
    └── OUTPUT.zst # combined stdout+stderr, zstd-compressed
```

`LATEST` always points at the most recent run of that command, regardless of tags or where
`artifacts_template` places the timestamped directory (see below).

Run `penrun -h` for the full list of flags.

## Quick start: batch mode

Batch mode (`-b`) reads a command - or command fragment - per line from stdin and runs each one through
`penrun`, sequentially by default:

```console
$ printf 'true\nfalse\ntrue\n' | penrun -b
```

Pass `-T` with a template to turn plain input lines into full commands; `{1}` is replaced with the
line (and may appear more than once). Every job here runs `curl`, so without `-N` they'd all land in
the same `curl/` directory and overwrite each other; `-N` names each job's directory after its input
line instead of the program name, keeping them apart under a `run-<timestamp>` directory nested inside
the command's own `curl/` directory:

```console
$ printf 'example.com\nexample.org\n' | penrun -b -N -T 'curl -Lo {1}.html https://{1}'
$ tree penrun-artifacts/curl
penrun-artifacts/curl
├── LATEST -> run-20260723-101334.123456
└── run-20260723-101334.123456
    ├── example.com
    │   ├── META.json
    │   └── OUTPUT.zst
    └── example.org
        ├── META.json
        └── OUTPUT.zst
```

Add `-j N` to run up to `N` jobs in parallel, `-S SEC` to sleep between starting jobs, and `-u` to stop
scheduling new jobs after the first failure:

```console
$ printf 'target1\ntarget2\ntarget3\n' | penrun -b -j 3 -T 'nmap -oA {1} {1}'
```

All jobs of one batch run share a single timestamp and land together under
`penrun-artifacts/run-<timestamp>/<command>/`, so a batch's results stay grouped in one place:

```console
$ printf 'true\nfalse\n' | penrun -b
$ tree penrun-artifacts/run-20260723-101334.123456
penrun-artifacts/run-20260723-101334.123456
├── false
│   ├── META.json
│   └── OUTPUT.zst
└── true
    ├── META.json
    └── OUTPUT.zst
```

For programmatic callers that already know each job's command and artifacts directory name, `-J`/`--json`
reads newline-delimited JSON objects instead of plain lines, bypassing `-T`/`{1}` entirely - one
`{"arg0": "...", "values": [...], "dirname": "..."}` per line. `arg0` is the executable, `values` are the
args after it, and `dirname` is optional (it falls back to `arg0`'s name, same as normal mode):

```console
$ printf '%s\n' \
    '{"arg0": "curl", "values": ["-Lo", "example.com.html", "https://example.com"], "dirname": "example.com"}' \
    '{"arg0": "curl", "values": ["-Lo", "example.org.html", "https://example.org"], "dirname": "example.org"}' \
  | penrun -b -J
```

## Python API

`penrun` exposes the same functionality as an importable library, so other Python tools can drive it
without going through the CLI - everything below is reachable from the top-level `penrun` import:

```python
import penrun

options = penrun.RunOptions(config=penrun.Config(artifacts_base="/data/penrun-artifacts"), tag="staging")

# Single command - equivalent to `penrun -t staging curl https://example.com`.
penrun.run(["curl", "https://example.com"], options)

# Batch - equivalent to the -J example above. arg0/argv are shared by every
# job that doesn't set its own InputItem.arg0, so jobs on the same program
# only need to spell out what actually differs between them.
data = penrun.InvocationData(
    arg0="curl",
    argv=["-Lo"],
    inputs=[
        penrun.InputItem(values=["example.com.html", "https://example.com"], dirname="example.com"),
        penrun.InputItem(values=["example.org.html", "https://example.org"], dirname="example.org"),
    ],
)
penrun.run_batched(data, options, named_jobs=True, batch=penrun.BatchOptions(jobs=2))
```

`run()`/`run_batched()` raise `penrun.CommandNotFoundError` if COMMAND doesn't exist, instead of exiting
the process; `penrun.load_config(path)` (used internally to parse `.penrun.toml`) raises
`penrun.ConfigError` for a broken config file. Both are `penrun.PenrunError` subclasses, each carrying a
matching `.exit_code` (e.g. `penrun.EXIT_CODE_JOB_FAILED`).

## Configuration

`penrun` looks for a config file in this order and stops at the first match: `./.penrun.toml`,
`$(git rev-parse --show-toplevel)/.penrun.toml`, then `~/.config/penrun/config.toml`. See
[`config.toml`](config.toml) for all available keys with explanations.

## Development

```console
$ just lint   # mypy, ty, ruff, shellcheck, reuse
$ just fmt    # ruff format + shfmt -w
$ just test   # pytest, and bats via `uv run penrun`
```
