#!/usr/bin/env bash

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

set -eu

# https://superuser.com/a/553236
trap 'kill "$(jobs -p)"' SIGINT SIGTERM EXIT

bats -r "$(dirname "$BASH_ARGV0")"
