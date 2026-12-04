#!/usr/bin/env bash
# Pivot2 worktree helper: one card = one worktree = one branch (Agent.md §6).
#   wt.sh new <card>   create ../pivot2-wt/<card> on branch wip/<card> from the current HEAD
#   wt.sh ls           list card worktrees and whether each is clean
#   wt.sh rm <card>    remove a clean card worktree and its branch (refuses if it has uncommitted changes)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WT_ROOT="$(cd "$ROOT/.." && pwd)/pivot2-wt"

die() { echo "wt: $*" >&2; exit 1; }

usage() {
  cat >&2 <<'EOF'
usage: scripts/wt.sh new <card> | ls | rm <card>
EOF
  exit 2
}

valid_card() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "invalid card id '$1' (allowed: letters, digits, . _ -)"
}

git_dir_of() {
  git -C "$1" rev-parse --path-format=absolute --git-common-dir
}

wt_path() {
  echo "${WT_ROOT}/$1"
}

# Link the heavy, untracked dependency trees from the main tree so a card tree is usable at once.
# The links are symlinks, which `.gitignore`'s `dir/` and `node_modules/` patterns do not match, so they
# are added to the repository's local exclude list (shared by all worktrees); otherwise every fresh tree
# would look dirty and `rm` would refuse.
link_deps() {
  local dst="$1"
  local item exclude
  exclude="$(git_dir_of "$dst")/info/exclude"
  for item in .venv frontend/node_modules; do
    if [ -e "${ROOT}/${item}" ] && [ ! -e "${dst}/${item}" ]; then
      mkdir -p "$(dirname "${dst}/${item}")"
      ln -s "${ROOT}/${item}" "${dst}/${item}"
      if ! grep -qxF "/${item}" "$exclude" 2>/dev/null; then
        printf '/%s\n' "$item" >> "$exclude"
      fi
    fi
  done
}

cmd_new() {
  local card="$1"
  valid_card "$card"
  local dst branch
  dst="$(wt_path "$card")"
  branch="wip/${card}"
  [ -e "$dst" ] && die "worktree already exists: $dst"
  git -C "$ROOT" show-ref --verify --quiet "refs/heads/${branch}" && die "branch already exists: ${branch}"
  mkdir -p "$WT_ROOT"
  git -C "$ROOT" worktree add -b "$branch" "$dst" HEAD >/dev/null
  link_deps "$dst"
  echo "worktree: $dst"
  echo "branch:   $branch"
  echo "base:     $(git -C "$ROOT" rev-parse --short HEAD)"
}

cmd_ls() {
  git -C "$ROOT" worktree list --porcelain | awk '
    /^worktree / { path = $2; branch = "" }
    /^branch /   { branch = $2 }
    /^$/         { if (path != "") { print path "\t" branch; path = "" } }
    END          { if (path != "") print path "\t" branch }
  ' | while IFS=$'\t' read -r path branch; do
    [ "$path" = "$ROOT" ] && continue
    local state="clean"
    if [ -n "$(git -C "$path" status --porcelain 2>/dev/null)" ]; then state="dirty"; fi
    printf '%-40s %-28s %s\n' "${path##*/}" "${branch#refs/heads/}" "$state"
  done
}

cmd_rm() {
  local card="$1"
  valid_card "$card"
  local dst branch
  dst="$(wt_path "$card")"
  branch="wip/${card}"
  [ -d "$dst" ] || die "no such worktree: $dst"
  if [ -n "$(git -C "$dst" status --porcelain)" ]; then
    echo "wt: refusing to remove $dst: uncommitted changes" >&2
    git -C "$dst" status --short >&2
    exit 1
  fi
  git -C "$ROOT" worktree remove "$dst"
  git -C "$ROOT" branch -d "$branch" >/dev/null
  rmdir "$WT_ROOT" 2>/dev/null || true
  echo "removed worktree $dst and branch $branch"
}

[ "$#" -ge 1 ] || usage
case "$1" in
  new) [ "$#" -eq 2 ] || usage; cmd_new "$2" ;;
  ls)  [ "$#" -eq 1 ] || usage; cmd_ls ;;
  rm)  [ "$#" -eq 2 ] || usage; cmd_rm "$2" ;;
  *)   usage ;;
esac
