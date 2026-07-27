#!/usr/bin/env bats

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

load setup

@test "without -e, META.json has no env key" {
	penrun true

	local meta
	meta="$(<penrun-artifacts/true/LATEST/META.json)"
	[[ "$(jq 'has("env")' <<<"$meta")" == "false" ]]
}

@test "-e includes the process environment penrun ran in as META.json's env key" {
	penrun -e true

	local meta
	meta="$(<penrun-artifacts/true/LATEST/META.json)"

	local command
	command="$(jq -r '.env.PENRUN_COMMAND' <<<"$meta")"
	[[ "$command" == "true" ]]

	local artifacts
	artifacts="$(jq -r '.env.PENRUN_ARTIFACTS' <<<"$meta")"
	[[ "$(basename "$(dirname "$artifacts")")" == "true" ]]
}

@test "check META.json file" {
	penrun ls -lah

	local meta
	meta="$(<penrun-artifacts/ls/LATEST/META.json)"

	(("$(jq ".exit_code" <<<"$meta")" == "0"))
	[[ "$(jq -r '.command | join(" ")' <<<"$meta")" == "ls -lah" ]]
	[[ "$(jq -r '.start_time' <<<"$meta")" != "" ]]
	[[ "$(jq -r '.end_time' <<<"$meta")" != "" ]]
}

@test "check OUTPUT.zstd file" {
	penrun echo "hans"

	[[ "$(trim_string "$(zstdcat penrun-artifacts/echo/LATEST/OUTPUT.zst)")" == "hans" ]]
}
