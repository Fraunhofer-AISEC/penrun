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

@test "-w kills a command that runs past the timeout" {
	run timeout 5 penrun -w 0.2 sleep 5

	[[ "$status" -eq 70 ]]
	[[ "$output" == *"timed out"* ]]

	local meta
	meta="$(<penrun-artifacts/sleep/LATEST/META.json)"
	[[ "$(jq -r '.exit_code' <<<"$meta")" == "null" ]]
	[[ "$(jq -r '.error' <<<"$meta")" == *"timed out"* ]]
}

@test "-w does not affect a command that finishes in time" {
	run penrun -w 5 true

	[[ "$status" -eq 0 ]]

	local meta
	meta="$(<penrun-artifacts/true/LATEST/META.json)"
	[[ "$(jq 'has("error")' <<<"$meta")" == "false" ]]
}

@test "-w kills a command that printed something before it hung" {
	run timeout 5 penrun -w 0.5 sh -c 'echo hi; exec sleep 10'

	[[ "$status" -eq 70 ]]
	[[ "$output" == *"timed out"* ]]
	[[ "$(zstdcat penrun-artifacts/sh/LATEST/OUTPUT.zst)" == "hi" ]]
}

@test "-w kills a command that closed its stdout" {
	run timeout 5 penrun -w 0.5 sh -c 'exec >&- 2>&-; exec sleep 10'

	[[ "$status" -eq 70 ]]
	[[ "$output" == *"timed out"* ]]
}

@test "an invalid -T template fails with a usage error" {
	local template
	for template in ' ' 'echo "{1}'; do
		run penrun -b -T "$template" <<<'x'

		[[ "$status" -eq 64 ]]
		[[ "$output" == *"invalid template"* ]]
	done
}

@test "an invalid artifacts_template is reported without a traceback" {
	local template
	for template in '{nope}' '{0}' '{base' '{base.nope}'; do
		printf 'artifacts_template = "%s"\n' "$template" >.penrun.toml
		run penrun true

		[[ "$status" -eq 70 ]]
		[[ "$output" == *"invalid artifacts_template"* ]]
	done
}

@test "-S and -w reject values that are no usable duration" {
	local option value
	for option in -S -w; do
		for value in -1 nan inf 1e300; do
			run penrun -b "$option$value" <<<'touch ran'

			[[ "$status" -eq 2 ]]
			[[ "$output" == *"not a valid number of seconds"* ]]
			[[ ! -e ran ]]
		done
	done
}

@test "short options can be combined" {
	run penrun -bNj2 -T 'echo {1}' <<<$'alpha\nbeta'
	[[ "$status" -eq 0 ]]
	[[ -d "penrun-artifacts/echo/LATEST/alpha" ]]

	run penrun -bNT 'printf {1}' <<<'gamma'
	[[ "$status" -eq 0 ]]
	[[ -d "penrun-artifacts/printf/LATEST/gamma" ]]
}

@test "-b combined with a command fails with a usage error" {
	run penrun -b touch ignored <<<'touch ran'

	[[ "$status" -eq 64 ]]
	[[ ! -e ran && ! -e ignored ]]
}

@test "-b combined with -d fails with a usage error" {
	run penrun -b -d out <<<'touch ran'

	[[ "$status" -eq 64 ]]
	[[ "$output" == *"can't be combined with -d"* ]]
	[[ ! -e ran && ! -e out ]]
}
