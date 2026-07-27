#!/usr/bin/env bash

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

set -eu

bats -r "$(dirname "$BASH_ARGV0")"
