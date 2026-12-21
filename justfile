# SPDX-FileCopyrightText: AISEC Pentesting Team
# SPDX-License-Identifier: CC0-1.0

default:
    @just --list

[private]
lint-mypy:
    mypy --pretty src tests

[private]
lint-ruff-check:
    ruff check

[private]
lint-ruff-format:
    ruff format --check

[private]
lint-shellcheck:
    find tests/bats \( -iname "*.bash" -or -iname "*.bats" -or -iname "*.sh" \) | xargs shellcheck

[private]
lint-reuse:
    reuse lint

[private]
lint-ty:
    ty check

lint: lint-mypy lint-ty lint-ruff-check lint-ruff-format lint-shellcheck lint-reuse

fmt:
    ruff check --fix-only
    ruff format
    find tests/bats \( -iname "*.bash" -or -iname "*.bats" -or -iname "*.sh" \) | xargs shfmt -w

test-pytest:
    python -m pytest -v tests/pytest

test-bats:
    ./tests/bats/run_bats.sh
    
test: test-pytest test-bats

release increment: (_release "release" increment)

pre-release premode increment="": (_release "pre-release" premode increment)

# Safe to run again: if HEAD already is the release commit, only the missing
# steps are done. Publishing the GitHub release triggers the upload to PyPI.
[positional-arguments]
_release kind *bumps:
    #!/usr/bin/env bash
    set -euo pipefail

    die() {
        echo "error: $*" >&2
        exit 1
    }

    kind="$1"
    bump=()
    for b in "${@:2}"; do
        [[ -z "$b" ]] || bump+=(--bump "$b")
    done

    current_kind() {
        if [[ "$(uv version --short)" =~ (a|b|rc|dev)[0-9]+ ]]; then
            echo "pre-release"
        else
            echo "release"
        fi
    }

    [[ -z "$(git status --porcelain)" ]] || die "the working tree is not clean"

    branch="$(git branch --show-current)"
    remote="$(git config "branch.$branch.remote")" || die "the branch has no upstream"
    upstream="$(git config "branch.$branch.merge")"

    # A pre-release commit may be followed by the final release right away.
    if [[ "$(git log -1 --format=%s)" == "$(uv version)" && "$(current_kind)" == "$kind" ]]; then
        echo "HEAD already is $(uv version), completing this $kind"
    else
        git fetch --quiet
        git merge-base --is-ancestor '@{upstream}' HEAD || die "the upstream branch has new commits"
        # Also undoes the bump on Ctrl-C; does nothing once it is committed.
        trap 'git restore --staged --worktree pyproject.toml uv.lock' EXIT
        uv version "${bump[@]}"
        [[ "$(current_kind)" == "$kind" ]] || die "$(uv version) is not a $kind"
        git commit -a -m "$(uv version)"
        trap - EXIT
    fi

    tag="v$(uv version --short)"
    if ! git rev-parse --quiet --verify "refs/tags/$tag" >/dev/null; then
        git tag -a -m "$(uv version)" "$tag"
    elif [[ "$(git rev-parse "$tag^{commit}")" != "$(git rev-parse HEAD)" ]]; then
        die "the tag $tag exists, but doesn't point to HEAD"
    fi

    # Not --follow-tags: it ignores a different tag of that name on the remote.
    git push --atomic --no-follow-tags "$remote" "HEAD:$upstream" "refs/tags/$tag"

    draft="$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null || true)"
    if [[ "$draft" == "true" ]]; then
        die "the GitHub release $tag is still a draft, run: gh release edit $tag --draft=false"
    elif [[ "$draft" == "false" ]]; then
        echo "the GitHub release $tag already exists"
    elif [[ "$kind" == "pre-release" ]]; then
        gh release create --verify-tag --prerelease "$tag"
    else
        gh release create --verify-tag "$tag"
    fi
