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

# The fetch refspecs every mirror should have, as `git config --get-all` lists them.
refspecs='+refs/heads/*:refs/heads/*
+refs/tags/*:refs/tags/*'

git config -f .gitmodules --get-regexp '^submodule\..*\.path$' |
  while read -r key path; do
    name=${key#submodule.}
    name=${name%.path}
    url=$(git config -f .gitmodules "submodule.$name.url")
    mirror="$mirrors/$(echo "$name" | tr '/' '_').git"

    if [ ! -d "$mirror" ]; then
      # Cloned under another name and renamed when complete, so another
      # worktree never sees a partial mirror.
      tmp="$mirror.$$.tmp"
      rm -rf "$tmp"
      retry git clone --bare --quiet "$url" "$tmp"
      # Another worktree may have made the mirror while this one cloned. `mv`
      # would then move tmp inside it, so check again just before.
      if [ -d "$mirror" ]; then rm -rf "$tmp"; else mv "$tmp" "$mirror"; fi
    fi
    # Branches and tags only. GitHub also serves refs/pull/*, often thousands
    # of them, which every fetch would have to walk. Mirrors made earlier with
    # `git clone --mirror` are changed over, and their pull refs deleted.
    # Only written when different, so worktrees set up at the same time do
    # not fight over the config lock.
    if [ "$(git -C "$mirror" config --get-all remote.origin.fetch || true)" != "$refspecs" ]; then
      git -C "$mirror" config --unset-all remote.origin.mirror || true
      git -C "$mirror" config --unset-all remote.origin.fetch || true
      git -C "$mirror" config --add remote.origin.fetch '+refs/heads/*:refs/heads/*'
      git -C "$mirror" config --add remote.origin.fetch '+refs/tags/*:refs/tags/*'
      git -C "$mirror" for-each-ref --format='delete %(refname)' refs/pull |
        git -C "$mirror" update-ref --stdin
    fi
    retry git -C "$mirror" fetch --prune --quiet

    retry git submodule update --reference "$mirror" --dissociate -- "$path"
  done
