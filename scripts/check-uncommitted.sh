#!/usr/bin/env bash
# Fails when what isn't committed yet holds a secret, or a term of your private denylist.
#
# The commit hooks read what a commit holds: gitleaks what is staged, whatever files
# pre-commit names, and the denylist the files it is handed, at `make lint` every file
# git knows. So a key in a file changed and not staged yet, or in a new file, was found
# by nothing before its commit. This finds it:
#
#   1. everything that isn't committed yet, staged or not, and every new file git
#      doesn't ignore, scanned by gitleaks as the commit hook scans a commit, with the
#      repository's rules (.gitleaks.toml): in a copy of the index, to which everything is
#      added, so that the real index is left as it is;
#   2. the new files git doesn't know yet, handed to check-denylist.sh, beside this one.
#      Nothing is run when there is none.
#
# pre-commit runs it as a second hook of the gitleaks repository, in that hook's
# environment, where `gitleaks` is on the PATH, at the manual stage alone: `make lint`
# runs it after the other hooks, with
#   uv run pre-commit run --hook-stage manual --all-files gitleaks-uncommitted
# Without --all-files, pre-commit would stash what isn't staged before it runs a hook.
# At a commit it never runs: there the first hook reads exactly what is committed, and a
# new file that isn't part of the commit would stop it.
#
# What it costs: `git add` into the copy writes the new files' contents into
# .git/objects, as any `git add` does, where they stay until git tidies them. Nothing of
# it is ever pushed.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$(git rev-parse --show-toplevel)"

# The copy of the index, in a folder of its own: a repository where nothing was ever
# staged has no index, and git makes one where none is, where it refuses an empty file.
# Named in full, under TMPDIR: given no name, macOS's mktemp puts it in the system's
# temporary folder for the user whatever TMPDIR says, as its manual has it.
copy="$(mktemp -d "${TMPDIR:-/tmp}/actio-index.XXXXXX")"
trap 'rm -rf "$copy"' EXIT
index="$copy/index"
real="$(git rev-parse --git-path index)"
if [ -f "$real" ]; then cp "$real" "$index"; fi
GIT_INDEX_FILE="$index" git add --all

status=0
GIT_INDEX_FILE="$index" gitleaks git --pre-commit --redact --staged --verbose || status=$?

if ! git ls-files -z --others --exclude-standard | xargs -0 -r "$here/check-denylist.sh"; then
  if [ "$status" -eq 0 ]; then status=1; fi
fi
exit "$status"
