#!/usr/bin/env bats

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

load setup

@test "-t suffixes the command's artifacts directory with the tag" {
	penrun -t staging true

	[[ -d "penrun-artifacts/true-staging" ]]
}

@test "-B uses the given base dir instead of ./penrun-artifacts" {
	penrun -B custom-base true

	[[ -d "custom-base/true" ]]
	[[ ! -d "penrun-artifacts" ]]
}

@test "-d uses the given dir as-is instead of generating one" {
	penrun -d my-run-dir true

	[[ -d "my-run-dir" ]]
	[[ -f "my-run-dir/META.json" ]]
}

@test "a .penrun.toml in the working directory is picked up automatically" {
	printf 'artifacts_base = "custom-base"\n' >.penrun.toml

	penrun true

	[[ -d "custom-base/true" ]]
}

@test "-c /dev/null ignores an otherwise-discovered config" {
	printf 'artifacts_base = "custom-base"\n' >.penrun.toml

	penrun -c /dev/null true

	[[ -d "penrun-artifacts/true" ]]
	[[ ! -d "custom-base" ]]
}

@test "-c with a nonexistent file fails" {
	run penrun -c does-not-exist.toml true

	[[ "$status" -ne 0 ]]
}

@test "invoking without -b and without a command fails with a usage error" {
	run penrun

	[[ "$status" -eq 64 ]]
}
