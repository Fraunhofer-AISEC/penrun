# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import contextlib
import sys


def log(*values: object) -> None:
    # Nobody reads our messages anymore (`penrun ... 2>&1 | head`); that is no
    # reason to stop working.
    with contextlib.suppress(OSError):
        print(*values, file=sys.stderr)
