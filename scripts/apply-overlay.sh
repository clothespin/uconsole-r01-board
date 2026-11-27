#!/usr/bin/env bash
# Apply this repo's overlay to a target root (an extracted image root, a chroot, a test scratch dir).
#
#   scripts/apply-overlay.sh <target-root> [--dry-run] [--manifest <file>]
#
# Rules:
#   1. Every entry in the manifest is verified (existence, size, sha256) **before** anything is
#      written. Any mismatch aborts with exit 2 and no target file is touched: a partial overlay is
#      indistinguishable from a broken one, so the script never produces one.
#   2. After writing, each installed file is verified again, in the target.
#   3. Applying twice is a no-op: files are overwritten with identical content and modes are reset.
#
# The overlay carries files only. Unit enablement (the `systemctl enable/disable` list) and the
# packages these files need belong to each distribution's provisioner, not here; see docs/GAPS.md.
set -euo pipefail

usage() { sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

target=""
dry_run=0
manifest=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry_run=1; shift ;;
    --manifest) manifest=${2:?--manifest needs a path}; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "apply-overlay: unknown option $1" >&2; exit 64 ;;
    *) [ -z "$target" ] || { echo "apply-overlay: one target root only" >&2; exit 64; }
       target=$1; shift ;;
  esac
done

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
manifest=${manifest:-$repo/files.sha256}
[ -n "$target" ] || { echo "apply-overlay: need a target root" >&2; usage >&2; exit 64; }
[ -f "$manifest" ] || { echo "apply-overlay: no manifest at $manifest" >&2; exit 66; }
[ -d "$target" ] || { echo "apply-overlay: target $target is not a directory" >&2; exit 66; }

# repo path -> path inside the target
dest_of() {
  case "$1" in
    overlay/*) printf '%s/%s' "${target%/}" "${1#overlay/}" ;;
    firmware/*) printf '%s/usr/lib/firmware/brcm/%s' "${target%/}" "${1#firmware/}" ;;
    *) return 1 ;;
  esac
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
entries=$tmp/entries
grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$manifest" > "$entries"

# --- pass 1: verify the manifest against the repo, and stage destinations -----------------------
n=0
fail=0
while read -r sha size mode path; do
  n=$((n + 1))
  src="$repo/$path"
  if ! dest=$(dest_of "$path"); then
    echo "MANIFEST ERROR: $path is neither overlay/ nor firmware/" >&2; fail=1; continue
  fi
  if [ -L "$src" ]; then
    got_sha=$(printf '%s' "$(readlink "$src")" | sha256sum | cut -d' ' -f1)
    got_size=$(printf '%s' "$(readlink "$src")" | wc -c | tr -d ' ')
    got_type='link'
  elif [ -f "$src" ]; then
    got_sha=$(sha256sum "$src" | cut -d' ' -f1)
    got_size=$(stat -c %s "$src")
    got_type='file'
  else
    echo "MANIFEST MISMATCH: $path is missing from the repo" >&2; fail=1; continue
  fi
  [ "$got_sha" = "$sha" ] || { echo "MANIFEST MISMATCH: $path sha256 $got_sha != $sha" >&2; fail=1; }
  [ "$got_size" = "$size" ] || { echo "MANIFEST MISMATCH: $path size $got_size != $size" >&2; fail=1; }
  printf '%s\t%s\t%s\t%s\t%s\n' "$got_type" "$mode" "$sha" "$src" "$dest" >> "$tmp/stage"
done < "$entries"

if [ "$fail" -ne 0 ]; then
  echo "apply-overlay: refusing to write — $n entries checked, manifest does not match the tree" >&2
  exit 2
fi
[ "$n" -gt 0 ] || { echo "apply-overlay: manifest is empty" >&2; exit 2; }
echo "apply-overlay: manifest verified ($n entries) -> ${target%/}"

if [ "$dry_run" -eq 1 ]; then
  echo "apply-overlay: --dry-run, nothing written"
  exit 0
fi

# --- pass 2: write -----------------------------------------------------------------------------
while IFS=$'\t' read -r type mode sha src dest; do
  mkdir -p "$(dirname "$dest")"
  if [ "$type" = link ]; then
    rm -f "$dest"
    ln -s "$(readlink "$src")" "$dest"
  else
    install -m "$mode" "$src" "$dest"
    chmod "$mode" "$dest"
  fi
done < "$tmp/stage"

# --- pass 3: verify what landed -----------------------------------------------------------------
bad=0
while IFS=$'\t' read -r type mode sha src dest; do
  if [ "$type" = link ]; then
    got=$(printf '%s' "$(readlink "$dest")" | sha256sum | cut -d' ' -f1)
  else
    got=$(sha256sum "$dest" | cut -d' ' -f1)
  fi
  if [ "$got" != "$sha" ]; then
    echo "POST-WRITE MISMATCH: $dest ($got != $sha)" >&2; bad=1
  fi
done < "$tmp/stage"

[ "$bad" -eq 0 ] || { echo "apply-overlay: written files do not verify" >&2; exit 3; }
echo "apply-overlay: applied and re-verified $n entries"
