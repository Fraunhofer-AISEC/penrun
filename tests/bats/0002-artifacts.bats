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

@test "OUTPUT.zst is complete even if the reader of our stdout goes away" {
	local rc
	rc="$(
		set +o pipefail
		{
			penrun seq 1 300000
			echo "$?" >rc
		} | head -n 1 >/dev/null
		cat rc
	)"

	[[ "$rc" == "0" ]]
	[[ "$(zstdcat penrun-artifacts/seq/LATEST/OUTPUT.zst | wc -l)" -eq 300000 ]]
	[[ "$(jq '.exit_code' penrun-artifacts/seq/LATEST/META.json)" == "0" ]]
}

@test "a closed stdout doesn't get in the way of the command" {
	# uv, which our penrun() goes through, would reopen it.
	command penrun echo hi >&-

	[[ "$(zstdcat penrun-artifacts/echo/LATEST/OUTPUT.zst)" == "hi" ]]
}

@test "the command doesn't outlive penrun when its output can't be written" {
	run bash -c 'uv run --project "$1" penrun sh -c "echo \$\$ >pid; echo hi; exec sleep 10" >/dev/full' _ "$PROJECT_DIR"

	[[ "$status" -eq 70 ]]
	[[ "$output" != *"Traceback"* ]]
	run ! kill -0 "$(<pid)"
}
