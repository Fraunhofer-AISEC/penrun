# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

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
from penrun.config import Config
from penrun.output import log
from penrun.process import PipelineSinks, run_pipeline

DEFAULT_TEMPLATE = "{base}/{scriptname}{tagsuffix}/run-{timestamp}"
DEFAULT_BATCH_TEMPLATE = "{base}/run-{timestamp}/{jobname}{tagsuffix}"
# Used instead of DEFAULT_BATCH_TEMPLATE when -N/--name-by-arg is given: jobs
# are named after their input line, so grouping them under the shared
# run-{timestamp} dir wouldn't tell different commands' batches apart. This
# nests run-{timestamp} under a directory named after the command instead,
# mirroring DEFAULT_TEMPLATE's job/datetime layout.
DEFAULT_BATCH_TEMPLATE_NAMED = "{base}/{scriptname}{tagsuffix}/run-{timestamp}/{jobname}"


def _resolve_executable(cmd: list[str]) -> list[str]:
    exe = cmd[0]
    if os.sep in exe or (os.altsep and os.altsep in exe):
        exe = str(Path(exe).resolve())
    return [exe, *cmd[1:]]


@dataclass(frozen=True, slots=True)
class RunRequest:
    cmd: list[str]
    tag: str = ""
    artifactsdir_override: Path | None = None
    base_override: Path | None = None
    chdir: bool = False
    # Explicit overrides for the {scriptname}/{jobname} artifacts_template
    # placeholders. None means: derive from cmd[0] (see _program_name).
    scriptname: str | None = None
    jobname: str | None = None
    mirror_to_stdout: bool = True
    # Opt-in: expand the artifacts placeholders (plus {artifacts}) into cmd
    # via str.format. Off by default because str.format over every argument
    # would break `find … -exec foo {} \;`, `jq '{a:1}'` and anything else
    # with literal braces - existing callers cannot retroactively be asked
    # to write `{{`.
    expand: bool = False
    # Set (along with `timestamp`) by BatchRunner so every job of one
    # batch shares a single timestamp and picks DEFAULT_BATCH_TEMPLATE.
    batch: bool = False
    # Batch mode picked DEFAULT_BATCH_TEMPLATE_NAMED (jobs nested under the
    # shared scriptname dir) rather than DEFAULT_BATCH_TEMPLATE (jobs named
    # after the plain scriptname) - see -N/--name-by-arg.
    group_by_executable: bool = False
    timestamp: str | None = None
    # Set by BatchRunner to tell apart the jobs of one batch whose artifacts
    # directory would be the same: a number above 1 is appended to its name.
    dir_number: int = 1
    include_env: bool = False
    timeout: float | None = None


class Runner:
    def __init__(self, config: Config) -> None:
        self._config = config

    def run(self, request: RunRequest) -> int:
        cmd = request.cmd

        placeholders = self._placeholders(request)
        artifactsdir, latest_dir = self._resolve_paths(request, placeholders)
        artifacts = ArtifactsDir(artifactsdir, latest_dir)
        artifacts.create()

        command_template = None
        if request.expand:
            expanded = expand_args(cmd, placeholders.as_dict() | {"artifacts": str(artifacts.path)})
            if expanded != cmd:
                command_template = cmd
            cmd = expanded

        if request.chdir:
            # The child's cwd is about to become artifacts.path, so a
            # relative executable path (e.g. "./scan.sh") must be resolved
            # against *this* process's cwd now, or the child would look
            # for it inside artifacts.path instead. Done after expansion, so
            # cmd[0] may itself be templated.
            cmd = _resolve_executable(cmd)

        env = os.environ.copy()
        env["PENRUN_COMMAND"] = shlex.join(cmd)
        env["PENRUN_ARTIFACTS"] = str(artifacts.path)

        try:
            return self._run_command(artifacts, cmd, env, request, command_template)
        finally:
            # Batch jobs stay quiet here: BatchRunner prints the one shared
            # run directory once every job is done, rather than N per-job
            # lines. In a finally so a command that failed - or timed out,
            # which raises - still says where its log ended up, which is
            # precisely when the reader needs it.
            if not request.batch:
                log(f"Artifacts directory: {artifacts.path}")

    def _placeholders(self, request: RunRequest) -> ArtifactsPlaceholders:
        jobname = request.jobname or self._program_name(request)
        return ArtifactsPlaceholders(
            base=str(self._base_dir(request)),
            scriptname=self._program_name(request),
            tag=request.tag,
            fragment=jobname,
            jobname=jobname,
            timestamp=request.timestamp or timestamp_now(),
        )

    def _resolve_paths(self, request: RunRequest, placeholders: ArtifactsPlaceholders) -> tuple[Path, Path]:
        if request.artifactsdir_override is not None:
            artifactsdir = self._absolute(request.artifactsdir_override)
            return artifactsdir, artifactsdir.parent

        template = self._config.artifacts_template or self._default_template(request)

        artifactsdir = self._absolute(render_artifactsdir(template, placeholders))
        if request.dir_number > 1:
            artifactsdir = artifactsdir.with_name(f"{artifactsdir.name}-{request.dir_number}")
        return artifactsdir, artifactsdir.parent

    def artifactsdir(self, request: RunRequest) -> Path:
        # Like batch_artifacts_root: only meaningful with a pinned timestamp.
        artifactsdir, _ = self._resolve_paths(request, self._placeholders(request))
        return artifactsdir

    def _default_template(self, request: RunRequest) -> str:
        if not request.batch:
            return DEFAULT_TEMPLATE
        if request.group_by_executable:
            return DEFAULT_BATCH_TEMPLATE_NAMED
        return DEFAULT_BATCH_TEMPLATE

    def _program_name(self, request: RunRequest) -> str:
        return request.scriptname or Path(request.cmd[0]).stem

    def _base_dir(self, request: RunRequest) -> Path:
        base = request.base_override or self._config.artifacts_base or Path.cwd().joinpath("penrun-artifacts")
        return self._absolute(Path(base))

    def _absolute(self, path: Path) -> Path:
        return path if path.is_absolute() else Path.cwd().joinpath(path)

    def batch_artifacts_root(self, request: RunRequest) -> Path:
        """The single directory a batch's jobs share.

        Per-job directories sit one level below the run-{timestamp} dir in
        both batch templates - DEFAULT_BATCH_TEMPLATE ends in
        {jobname}{tagsuffix}, DEFAULT_BATCH_TEMPLATE_NAMED nests {jobname}
        under {scriptname} - so the shared root is the parent either way.
        An explicit artifactsdir override collapses that: every job writes
        into the one directory the caller named, which is then the root.

        Only safe to recompute the path like this because BatchRunner pins
        request.timestamp for the whole batch; without that, _placeholders
        would invent a fresh timestamp and name a directory that was never
        created.
        """
        if request.artifactsdir_override is not None:
            return self._absolute(request.artifactsdir_override)
        artifactsdir, _ = self._resolve_paths(request, self._placeholders(request))
        return artifactsdir.parent

    def update_batch_latest(self, request: RunRequest) -> None:
        # Batch jobs share one run-{timestamp} directory (see
        # DEFAULT_BATCH_TEMPLATE / DEFAULT_BATCH_TEMPLATE_NAMED), so a
        # per-job LATEST symlink placed next to it would just have every
        # job in the batch fight over the same link. Instead, batch mode
        # gets a single LATEST pointing at that shared run directory - at
        # the top of the artifacts base normally, or nested under the
        # command's own directory when -N/--name-by-arg groups jobs under
        # DEFAULT_BATCH_TEMPLATE_NAMED instead.
        if request.artifactsdir_override is not None:
            return
        run_dir = self.batch_artifacts_root(request)
        if request.group_by_executable and self._config.artifacts_template is None:
            latest_dir = run_dir.parent
        else:
            latest_dir = self._base_dir(request)
        update_latest_symlink(latest_dir.joinpath("LATEST"), run_dir)

    def _run_command(
        self,
        artifacts: ArtifactsDir,
        cmd: list[str],
        env: dict[str, str],
        request: RunRequest,
        command_template: list[str] | None,
    ) -> int:
        if not request.batch:
            artifacts.update_latest_symlink()

        start = now_iso()
        sinks = PipelineSinks(
            raw_out_path=artifacts.output_path(),
            mirror_to_stdout=request.mirror_to_stdout,
        )
        cwd = artifacts.path if request.chdir else None

        exit_code: int | None = None
        error: str | None = None
        try:
            exit_code = run_pipeline(cmd, env, sinks, cwd=cwd, timeout=request.timeout)
            return exit_code
        except BaseException as e:
            # Something failed on the Python side (a timeout, or a Ctrl-C -
            # hence BaseException) rather than the command itself: record it
            # in META.json, then let the caller see the same exception it
            # would've gotten anyway. KeyboardInterrupt's str() is empty, so
            # fall back to the class name to keep `error` meaningful.
            error = str(e) or type(e).__name__
            raise
        finally:
            artifacts.write_meta(
                RunResult(
                    command=cmd,
                    start_time=start,
                    end_time=now_iso(),
                    exit_code=exit_code,
                    env=env if request.include_env else None,
                    error=error,
                    command_template=command_template,
                )
            )
