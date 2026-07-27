# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

import sys


def log(*values: object) -> None:
    print(*values, file=sys.stderr)
