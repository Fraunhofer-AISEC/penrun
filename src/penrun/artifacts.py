# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from penrun.exceptions import ConfigError

# Everything str.format raises for a malformed or unknown placeholder.
_FORMAT_ERRORS = (AttributeError, LookupError, TypeError, ValueError)


@dataclass(frozen=True, slots=True)
class ArtifactsPlaceholders:
    base: str
    scriptname: str
    tag: str
    fragment: str
    jobname: str
    timestamp: str

    @property
    def tagsuffix(self) -> str:
        return f"-{self.tag}" if self.tag else ""

    def as_dict(self) -> dict[str, str]:
        return {
            "base": self.base,
            "scriptname": self.scriptname,
            "tag": self.tag,
            "tagsuffix": self.tagsuffix,
            "fragment": self.fragment,
            "jobname": self.jobname,
            "timestamp": self.timestamp,
        }


def render_artifactsdir(template: str, placeholders: ArtifactsPlaceholders) -> Path:
    try:
        rendered = template.format(**placeholders.as_dict())
    except _FORMAT_ERRORS as e:
        raise ConfigError(f"invalid artifacts_template placeholder: {e}") from e
    return Path(rendered)


def expand_args(args: list[str], values: dict[str, str]) -> list[str]:
    out = []
    for arg in args:
        try:
            out.append(arg.format(**values))
        except _FORMAT_ERRORS as e:
            raise ConfigError(f"invalid placeholder in argument {arg!r}: {e}") from e
    return out


def timestamp_now() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S.%f")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def update_latest_symlink(link_path: Path, target: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()
    link_path.symlink_to(os.path.relpath(target, link_path.parent))


@dataclass(frozen=True, slots=True)
class RunResult:
    command: list[str]
    start_time: str
    end_time: str
    # None (along with a non-empty `error`) means the command's own exit
    # code was never observed - e.g. it was killed for running past --timeout.
    exit_code: int | None
    env: dict[str, str] | None = None
    error: str | None = None
    # The pre-expansion argv, set only when RunRequest.expand actually
    # changed it - `command` then records what really ran, this records the
    # intent, so a log stays diffable across runs whose only difference is
    # the timestamped path.
    command_template: list[str] | None = None


class ArtifactsDir:
    def __init__(self, path: Path, latest_dir: Path) -> None:
        self.path = path
        self._latest_dir = latest_dir

    def create(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)

    def output_path(self) -> Path:
        return self.path.joinpath("OUTPUT.zst")

    def update_latest_symlink(self) -> None:
        update_latest_symlink(self._latest_dir.joinpath("LATEST"), self.path)

    def write_meta(self, result: RunResult) -> None:
        meta: dict[str, object] = {"command": result.command}
        if result.command_template is not None:
            meta["command_template"] = result.command_template
        meta["start_time"] = result.start_time
        meta["end_time"] = result.end_time
        meta["exit_code"] = result.exit_code
        if result.env is not None:
            meta["env"] = result.env
        if result.error:
            meta["error"] = result.error
        self.path.joinpath("META.json").write_text(json.dumps(meta) + "\n")
