#!/usr/bin/env bats

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

load setup

@test "invoke penrun without parameters" {
	mkdir foo

	penrun ls -lah

	[[ -d "penrun-artifacts" ]]
}

@test "output is mirrored while the command is still running" {
	penrun sh -c 'echo first; while [ ! -e seen ]; do sleep 0.1; done' >live &
	local pid=$!

	local i
	for ((i = 0; i < 50; i++)); do
		[[ -s live ]] && break
		sleep 0.1
	done
	local early
	early="$(<live)"

	touch seen
	wait "$pid"
	[[ "$early" == "first" ]]
}

@test "a file that isn't executable is reported without a traceback" {
	touch noexec

	run penrun ./noexec

	[[ "$status" -eq 70 ]]
	[[ "$output" == *"cannot execute ./noexec"* ]]
	[[ "$output" != *"Traceback"* ]]
}

@test "a command killed by a signal yields the shell's exit code" {
	run penrun sh -c 'kill -9 $$'

	[[ "$status" -eq 137 ]]
}
