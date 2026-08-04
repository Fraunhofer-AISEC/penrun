# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from penrun import config as config_mod
from penrun.config import Config, load_config, resolve_config
from penrun.exceptions import ConfigError, PenrunError


def test_load_config_reads_known_keys(tmp_path: Path) -> None:
    path = tmp_path / ".penrun.toml"
    path.write_text('artifacts_base = "/tmp/x"\nlock = "/tmp/lock"\n')

    config = load_config(path)

    assert config.artifacts_base == "/tmp/x"
    assert config.lock == "/tmp/lock"
    assert config.artifacts_template is None


def test_load_config_rejects_an_unknown_key(tmp_path: Path) -> None:
    path = tmp_path / ".penrun.toml"
    path.write_text('nope = "x"\n')

    with pytest.raises(ConfigError):
        load_config(path)


def test_load_config_rejects_a_value_of_the_wrong_type(tmp_path: Path) -> None:
    path = tmp_path / ".penrun.toml"
    path.write_text("lock = 123\n")

    with pytest.raises(ConfigError):
        load_config(path)


def test_load_config_rejects_invalid_toml(tmp_path: Path) -> None:
    path = tmp_path / ".penrun.toml"
    path.write_text("this is not = valid [[[ toml")

    with pytest.raises(ConfigError):
        load_config(path)


@pytest.fixture
def _no_leaked_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # resolve_config() exports env vars as a side effect via os.environ
    # directly (children need to see it), not via monkeypatch.setenv - so
    # it isn't reverted automatically. Clear it ourselves either way.
    for key in (config_mod.ENV_PWD_CONF, config_mod.ENV_GIT_ROOT_CONF, config_mod.ENV_USER_CONF):
        monkeypatch.delenv(key, raising=False)
    yield
    for key in (config_mod.ENV_PWD_CONF, config_mod.ENV_GIT_ROOT_CONF, config_mod.ENV_USER_CONF):
        os.environ.pop(key, None)


def test_resolve_config_with_an_explicit_path_loads_it(tmp_path: Path, _no_leaked_env: None) -> None:
    path = tmp_path / "explicit.toml"
    path.write_text('artifacts_base = "/tmp/x"\n')

    config = resolve_config(path)

    assert config.artifacts_base == "/tmp/x"


def test_resolve_config_explicit_dev_null_returns_a_bare_config(_no_leaked_env: None) -> None:
    assert resolve_config("/dev/null") == Config()


def test_resolve_config_rejects_a_missing_explicit_path(tmp_path: Path, _no_leaked_env: None) -> None:
    with pytest.raises(PenrunError):
        resolve_config(tmp_path / "nope.toml")


def test_resolve_config_without_an_explicit_path_uses_the_search_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _no_leaked_env: None
) -> None:
    pwd_conf = tmp_path / "pwd.toml"
    pwd_conf.write_text('artifacts_base = "/tmp/pwd"\n')
    git_conf = tmp_path / "git.toml"
    git_conf.write_text('artifacts_base = "/tmp/git"\n')
    monkeypatch.setattr(
        config_mod,
        "find_config_paths",
        lambda: {config_mod.ENV_PWD_CONF: pwd_conf, config_mod.ENV_GIT_ROOT_CONF: git_conf},
    )

    config = resolve_config()

    assert config.artifacts_base == "/tmp/pwd"


def test_resolve_config_exports_every_found_path_as_an_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, _no_leaked_env: None
) -> None:
    pwd_conf = tmp_path / "pwd.toml"
    pwd_conf.write_text('artifacts_base = "/tmp/pwd"\n')
    user_conf = tmp_path / "user.toml"
    user_conf.write_text('artifacts_base = "/tmp/user"\n')
    monkeypatch.setattr(
        config_mod,
        "find_config_paths",
        lambda: {config_mod.ENV_PWD_CONF: pwd_conf, config_mod.ENV_USER_CONF: user_conf},
    )

    resolve_config()

    assert os.environ[config_mod.ENV_PWD_CONF] == str(pwd_conf)
    assert os.environ[config_mod.ENV_USER_CONF] == str(user_conf)


def test_resolve_config_falls_back_to_a_bare_config_when_nothing_is_found(
    monkeypatch: pytest.MonkeyPatch, _no_leaked_env: None
) -> None:
    monkeypatch.setattr(config_mod, "find_config_paths", dict)

    assert resolve_config() == Config()
