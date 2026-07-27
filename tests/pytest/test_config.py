# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path

import pytest

from penrun.config import load_config
from penrun.exceptions import ConfigError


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
