# SPDX-FileCopyrightText: AISEC Pentesting Team
# SPDX-License-Identifier: CC0-1.0

lint:
    ruff check
    mypy src
    ty check
    find . \( -iname "*.sh" -or -iname "*.bats" \) | xargs shellcheck
    find . \( -iname "*.sh" -or -iname "*.bats" \) | xargs shfmt -d

fmt:
    # find src \( -iname "*.sh" -or -iname "*.bats" \) | xargs shfmt -w
    ruff check --fix-only
    ruff format

test:
    bats -x -r tests
