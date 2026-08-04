# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import os
import subprocess
import tomllib
import types
import typing
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from penrun.exceptions import ConfigError, PenrunError

CONFIG_FILENAME = ".penrun.toml"
USER_CONFIG_PATH = Path("~/.config/penrun/config.toml").expanduser()

ENV_PWD_CONF = "PENRUN_PWD_CONF"
ENV_GIT_ROOT_CONF = "PENRUN_GIT_ROOT_CONF"
ENV_USER_CONF = "PENRUN_USER_CONF"

# Precedence order: first match wins, and stops the search.
_SEARCH_ORDER = (ENV_PWD_CONF, ENV_GIT_ROOT_CONF, ENV_USER_CONF)


@dataclass(frozen=True, slots=True)
class Config:
    artifacts_base: str | None = None
    # None means: use runner.DEFAULT_TEMPLATE, or runner.DEFAULT_BATCH_TEMPLATE
    # in batch mode - see there.
    artifacts_template: str | None = None
    lock: str | None = None


def find_config_paths() -> dict[str, Path]:
    paths: dict[str, Path] = {}

    pwd_conf = Path.cwd().joinpath(CONFIG_FILENAME)
    if pwd_conf.is_file():
        paths[ENV_PWD_CONF] = pwd_conf

    git_root_conf = _git_root_config()
    if git_root_conf is not None:
        paths[ENV_GIT_ROOT_CONF] = git_root_conf

    if USER_CONFIG_PATH.is_file():
        paths[ENV_USER_CONF] = USER_CONFIG_PATH

    return paths


def select_config_path(paths: dict[str, Path]) -> Path | None:
    for key in _SEARCH_ORDER:
        if key in paths:
            return paths[key]
    return None


def load_config(path: Path) -> Config:
    with path.open("rb") as f:
        try:
            data = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"invalid config {path}: {e}") from e

    return _build_config(path, data)


# The search order a caller gets for free: ./.penrun.toml, then the git
# root's, then ~/.config/penrun/config.toml - first match wins. As a side
# effect (matching the CLI's long-standing behaviour), every path that was
# found - not just the chosen one - is exported as PENRUN_PWD_CONF/
# PENRUN_GIT_ROOT_CONF/PENRUN_USER_CONF so child processes can see the same
# candidates this process saw.
def resolve_config(explicit: str | Path | None = None) -> Config:
    if explicit:
        path = Path(explicit)
        if str(path) != "/dev/null" and not path.is_file():
            raise PenrunError("config does not exist")
        for key, value in find_config_paths().items():
            os.environ[key] = str(value)
        if str(path) == "/dev/null":
            return Config()
        return load_config(path)

    paths = find_config_paths()
    for key, value in paths.items():
        os.environ[key] = str(value)
    chosen = select_config_path(paths)
    return load_config(chosen) if chosen else Config()


def _git_root_config() -> Path | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError, FileNotFoundError:
        return None

    conf = Path(result.stdout.strip()).joinpath(CONFIG_FILENAME)
    return conf if conf.is_file() else None


def _build_config(path: Path, data: dict[str, Any]) -> Config:
    hints = typing.get_type_hints(Config)
    allowed = {f.name for f in fields(Config)}

    for key, value in data.items():
        if key not in allowed:
            raise ConfigError(f"invalid config {path}: unknown key '{key}'")
        if not _matches_type(value, hints[key]):
            raise ConfigError(f"invalid config {path}: '{key}' has the wrong type")

    return Config(**data)


def _matches_type(value: Any, tp: Any) -> bool:
    origin = typing.get_origin(tp)

    # TOML has no null literal, so a present key is always checked against
    # the non-None member of a `X | None` union.
    if origin is types.UnionType:
        return any(_matches_type(value, arg) for arg in typing.get_args(tp) if arg is not type(None))
    if origin is list:
        (elem_type,) = typing.get_args(tp) or (Any,)
        return isinstance(value, list) and all(_matches_type(v, elem_type) for v in value)
    if tp is str:
        return isinstance(value, str)
    return False
