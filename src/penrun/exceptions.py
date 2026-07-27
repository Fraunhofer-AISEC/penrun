# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

from penrun.constants import EXIT_CODE_EX_SOFTWARE, EXIT_CODE_EX_USAGE


class PenrunError(Exception):
    def __init__(self, message: str, exit_code: int = EXIT_CODE_EX_SOFTWARE) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class UsageError(PenrunError):
    def __init__(self, message: str) -> None:
        super().__init__(message, EXIT_CODE_EX_USAGE)


class ConfigError(PenrunError):
    pass


class CommandNotFoundError(PenrunError):
    def __init__(self, command: str) -> None:
        super().__init__(f"command not found: {command}")
        self.command = command
