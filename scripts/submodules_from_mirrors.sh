#!/bin/sh
# Usage: scripts/submodules_from_mirrors.sh MIRROR_DIR
#
# Check out every submodule at the commit this repository records, like
# `make submodules`, but copy git objects from a bare mirror of each submodule
# in MIRROR_DIR. `make ai-setup` shares MIRROR_DIR across worktrees, so a new
# worktree only fetches commits made since the last setup instead of cloning
# each repository from GitHub.
#
# - The checkout has full history and tags (setuptools_scm reads them), so no
#   later --unshallow fetch is needed.
# - --dissociate copies the objects, so the worktree does not depend on the
#   mirror afterwards and the mirror can be deleted at any time.
# - Network steps are retried, since a long fetch from GitHub can drop.
set -eu

mirrors=$1
mkdir -p "$mirrors"

retry() {
  n=1
  until "$@"; do
    if [ "$n" -ge 3 ]; then return 1; fi
    n=$((n + 1))
    echo "Retrying ($n/3): $*" >&2
    sleep 5
  done
}

git submodule init

git config -f .gitmodules --get-regexp '^submodule\..*\.path$' |
  while read -r key path; do
    name=${key#submodule.}
    name=${name%.path}
    url=$(git config -f .gitmodules "submodule.$name.url")
    mirror="$mirrors/$(echo "$name" | tr '/' '_').git"

    if [ -d "$mirror" ]; then
      retry git -C "$mirror" fetch --prune --quiet
    else
      # Cloned under another name and renamed when complete, so another
      # worktree never sees a partial mirror.
      tmp="$mirror.$$.tmp"
      rm -rf "$tmp"
      retry git clone --mirror --quiet "$url" "$tmp"
      mv "$tmp" "$mirror" 2>/dev/null || rm -rf "$tmp"
    fi

    retry git submodule update --reference "$mirror" --dissociate -- "$path"
  done
