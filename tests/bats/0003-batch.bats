#!/usr/bin/env bats

# SPDX-FileCopyrightText: AISEC Pentesting Team
#
# SPDX-License-Identifier: Apache-2.0

load setup

@test "batch mode runs every input line and groups them under one run-timestamp dir" {
	run penrun -b <<<$'true\necho'

	[[ "$status" -eq 0 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/true" ]]
	[[ -d "penrun-artifacts/${run_dir}/echo" ]]
}

@test "batch mode: a failing job doesn't stop the rest, exit code reflects the failure" {
	run penrun -b <<<$'true\nfalse'

	[[ "$status" -eq 1 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/true" ]]
	[[ -d "penrun-artifacts/${run_dir}/false" ]]
}

@test "-u stops scheduling further jobs after the first failure" {
	run penrun -b -u <<<$'false\ntrue'

	[[ "$status" -eq 2 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/false" ]]
	[[ ! -d "penrun-artifacts/${run_dir}/true" ]]
}

@test "-N/-T names each job's directory after its input line, nested under the shared program" {
	run penrun -b -N -T 'echo {1}' <<<$'alpha\nbeta'

	[[ "$status" -eq 0 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/echo/LATEST)"
	[[ -d "penrun-artifacts/echo/${run_dir}/alpha" ]]
	[[ -d "penrun-artifacts/echo/${run_dir}/beta" ]]
}

@test "-T repeats {1} as often as it appears in the template" {
	penrun -b -N -T 'echo {1} says {1}' <<<'hi'

	local meta
	meta="$(<penrun-artifacts/echo/LATEST/hi/META.json)"
	[[ "$(jq -r '.command | join(" ")' <<<"$meta")" == "echo hi says hi" ]]
}

@test "-j runs jobs in parallel and still produces one artifacts dir per job" {
	run penrun -b -j 3 -N -T 'true' <<<$'target1\ntarget2\ntarget3'

	[[ "$status" -eq 0 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/true/LATEST)"
	[[ -d "penrun-artifacts/true/${run_dir}/target1" ]]
	[[ -d "penrun-artifacts/true/${run_dir}/target2" ]]
	[[ -d "penrun-artifacts/true/${run_dir}/target3" ]]
}

@test "batch mode skips lines that don't shlex-split, but still runs the rest" {
	run penrun -b <<<$'echo "unterminated\ntrue'

	[[ "$status" -eq 0 ]]
	[[ "$output" == *"invalid command"* ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/true" ]]
}

@test "-J reads newline-delimited JSON objects as ready-made batch items" {
	run penrun -b -J <<<'{"executable": "echo", "args": ["alpha"], "dirname": "alpha"}
{"executable": "echo", "args": ["beta"], "dirname": "beta"}'

	[[ "$status" -eq 0 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/alpha" ]]
	[[ -d "penrun-artifacts/${run_dir}/beta" ]]

	local meta
	meta="$(<"penrun-artifacts/${run_dir}/alpha/META.json")"
	[[ "$(jq -r '.command | join(" ")' <<<"$meta")" == "echo alpha" ]]
}

@test "-J allows a different executable per job and falls back to its name when dirname is omitted" {
	run penrun -b -J <<<'{"executable": "true", "args": []}
{"executable": "false", "args": []}'

	[[ "$status" -eq 1 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/true" ]]
	[[ -d "penrun-artifacts/${run_dir}/false" ]]
}

@test "-J skips lines that aren't valid JSON items, but still runs the rest" {
	run penrun -b -J <<<'not json
{"executable": "true", "args": [], "dirname": "ok"}'

	[[ "$status" -eq 0 ]]
	[[ "$output" == *"invalid batch item"* ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/LATEST)"
	[[ -d "penrun-artifacts/${run_dir}/ok" ]]
}

@test "-J combined with -T fails with a usage error" {
	run penrun -b -J -T 'true {1}' <<<'{"executable": "true", "args": [], "dirname": "x"}'

	[[ "$status" -eq 64 ]]
}

@test "-J combined with -N still nests jobs under the shared program's directory" {
	run penrun -b -J -N <<<'{"executable": "true", "args": [], "dirname": "custom-name"}'

	[[ "$status" -eq 0 ]]

	local run_dir
	run_dir="$(readlink penrun-artifacts/true/LATEST)"
	[[ -d "penrun-artifacts/true/${run_dir}/custom-name" ]]
}

@test "batch mode: a missing command doesn't stop the rest" {
	run penrun -b <<<$'does-not-exist-xyz\ntrue'

	[[ "$status" -eq 1 ]]
	[[ "$output" == *"command not found: does-not-exist-xyz"* ]]
	[[ -f "penrun-artifacts/LATEST/true/META.json" ]]
}

@test "batch mode: a job that times out doesn't stop the rest" {
	run penrun -b -w 0.5 <<<$'sleep 10\ntrue'

	[[ "$status" -eq 1 ]]
	[[ "$output" == *"timed out"* ]]
	[[ -f "penrun-artifacts/LATEST/true/META.json" ]]
}

@test "batch mode: a directory name that is too long only fails its own job" {
	local long
	long="$(printf 'a%.0s' {1..300})"

	run penrun -b -N -T 'echo {1}' <<<"$long"$'\nok'

	[[ "$status" -eq 1 ]]
	[[ "$output" != *"Traceback"* ]]
	[[ -f "penrun-artifacts/echo/LATEST/ok/META.json" ]]
}

@test "-u with -j stops at a failure while an earlier job is still running" {
	run penrun -b -u -j 2 <<<$'sleep 2\nfalse\ntouch a\ntouch b\ntouch c'

	[[ "$status" -eq 2 ]]
	[[ ! -e a && ! -e b && ! -e c ]]
}

@test "-J keeps a job's directory inside the run directory" {
	run penrun -b -J <<<'{"executable": "true", "args": [], "dirname": "../../escaped"}'

	[[ "$status" -eq 0 ]]
	[[ ! -e "escaped" ]]
	[[ -f "penrun-artifacts/LATEST/.._.._escaped/META.json" ]]
}

@test "-J treats a null dirname like an omitted one" {
	run penrun -b -J <<<'{"executable": "true", "args": [], "dirname": null}'

	[[ "$status" -eq 0 ]]
	[[ -f "penrun-artifacts/LATEST/true/META.json" ]]
}

@test "batch mode runs every job even if nobody reads our messages" {
	local rc
	rc="$(
		set +o pipefail
		{
			sleep 0.5
			penrun -b <<<$'touch a\ntouch b' 2>&1
			echo "$?" >rc
		} | true
		cat rc
	)"

	[[ "$rc" == "0" ]]
	[[ -e a && -e b ]]
}

@test "-J: a NUL byte in an item only fails its own job" {
	run penrun -b -J <<<'{"executable": "echo", "args": ["\u0000"]}
{"executable": "true", "args": [], "dirname": "a\u0000b"}
{"executable": "true", "args": []}'

	[[ "$status" -eq 1 ]]
	[[ "$output" != *"Traceback"* ]]
	[[ -f "penrun-artifacts/LATEST/true/META.json" ]]
}

@test "batch mode: jobs of the same name get their own numbered directory" {
	local jobs
	for jobs in 1 3; do
		run penrun -b -j "$jobs" -B "out-$jobs" <<<$'echo one\necho two\necho three'

		[[ "$status" -eq 0 ]]
		[[ "$(zstdcat "out-$jobs/LATEST/echo/OUTPUT.zst")" == "one" ]]
		[[ "$(zstdcat "out-$jobs/LATEST/echo-2/OUTPUT.zst")" == "two" ]]
		[[ "$(zstdcat "out-$jobs/LATEST/echo-3/OUTPUT.zst")" == "three" ]]
	done
}

@test "batch mode: a numbered directory doesn't clash with a job of that name" {
	run penrun -b -N -T 'echo {1}' <<<$'a\na\na-2\na'

	[[ "$status" -eq 0 ]]
	[[ "$(cd penrun-artifacts/echo/LATEST && echo *)" == "a a-2 a-2-2 a-3" ]]
}

@test "batch mode: jobs don't overwrite each other with a template without {jobname}" {
	printf 'artifacts_template = "{base}/run-{timestamp}"\n' >.penrun.toml

	run penrun -b <<<$'echo one\necho two'

	[[ "$status" -eq 0 ]]
	[[ "$(find penrun-artifacts -name OUTPUT.zst | wc -l)" -eq 2 ]]
}
