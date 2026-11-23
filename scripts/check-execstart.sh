#!/usr/bin/env bash
# Check that every binary a shipped unit names is provided — by this overlay, or by a package the
# image is supposed to install.
#
#   scripts/check-execstart.sh [--sysroot <dir>] [--packages <file>]
#
# A path counts as provided if the overlay carries it, or if the sysroot's pacman database gives it
# an owner named in provision/packages.txt (what the image must install) or in
# provision/packages.lock (what the pinned base rootfs already contains).
#
# Without --sysroot the check can only answer the overlay half (it says so in the output).
# With --sysroot (an extracted image root with the overlay already applied) each path that is not
# overlay-provided is looked up in the sysroot's pacman database, and the owning package is compared
# with provision/packages.txt.
#
# Exit: 0 all provided, 1 at least one gap (printed as GAP), 64 usage error.
#
# Heuristic, deliberately simple: every `Exec*=` value is scanned for absolute paths, because
# `/bin/sh -c 'dev=$(...); exec /usr/bin/gpsd ...'` hides the real binary inside a shell string.
# Over-reporting a path that happens to be a directory argument is preferable to missing one.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
sysroot=""
packages="$repo/provision/packages.txt"
while [ $# -gt 0 ]; do
  case "$1" in
    --sysroot) sysroot=${2:?}; shift 2 ;;
    --packages) packages=${2:?}; shift 2 ;;
    -h|--help) sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "check-execstart: unknown argument $1" >&2; exit 64 ;;
  esac
done
[ -f "$packages" ] || { echo "check-execstart: no package list at $packages" >&2; exit 66; }

pkg_names=$(grep -v '^\s*#' "$packages" | awk 'NF {print $1}' | sort -u)
lock=${packages%/*}/packages.lock
lock_names=""
[ -f "$lock" ] && lock_names=$(grep -v '^\s*#' "$lock" | awk 'NF {print $1}' | sort -u)

# pacman db: file path -> owning package (first owner wins; paths here have one owner)
owner_of() {
  local want=$1 dir
  [ -n "$sysroot" ] || return 1
  [ -d "$sysroot/var/lib/pacman/local" ] || return 1
  for dir in "$sysroot"/var/lib/pacman/local/*/; do
    # pacman records paths without a leading slash
    if grep -qx -- "${want#/}" "$dir/files" 2>/dev/null; then
      basename "$dir" | sed 's/-[^-]*-[^-]*$//'
      return 0
    fi
  done
  return 1
}

overlay_has() { [ -f "$repo/overlay$1" ] || [ -L "$repo/overlay$1" ]; }

gaps=0
printf '%-44s %-34s %s\n' UNIT PATH PROVIDED-BY
printf '%-44s %-34s %s\n' '----' '----' '-----------'

while IFS= read -r -d '' unit; do
  rel=${unit#"$repo"/overlay/}
  while IFS= read -r line; do
    value=${line#*=}
    value=${value#-}                      # systemd's "ignore failure" prefix
    for p in $(printf '%s' "$value" | grep -o '/[A-Za-z0-9._/+-]*' | sort -u); do
      case "$p" in
        /run/*|/var/*|/dev/*|/proc/*|/sys/*|/tmp/*) continue ;;   # runtime paths, not binaries
      esac
      if overlay_has "$p"; then
        printf '%-44s %-34s %s\n' "$rel" "$p" "overlay"
      elif [ -n "$sysroot" ] && [ -e "${sysroot%/}$p" ]; then
        # /bin -> /usr/bin and friends: resolve inside the sysroot, then look the real path up in
        # the pacman db, which records /usr/bin/sh and never /bin/sh.
        real=$(readlink -f "${sysroot%/}$p")
        want=${real#"${sysroot%/}"}
        # prefer the name the unit uses; fall back to the resolved one for /bin -> /usr/bin and
        # /usr/bin/python3 -> python3.14, where the db records only one of the two names
        owner=$(owner_of "$p" || owner_of "$want" || true)
        if [ -n "${owner:-}" ]; then
          if printf '%s\n' "$pkg_names" | grep -qx -- "$owner"; then
            printf '%-44s %-34s %s\n' "$rel" "$p" "package $owner"
          elif [ -n "$lock_names" ] && printf '%s\n' "$lock_names" | grep -qx -- "$owner"; then
            printf '%-44s %-34s %s\n' "$rel" "$p" "package $owner (base, in packages.lock)"
          else
            printf '%-44s %-34s %s\n' "$rel" "$p" "package $owner (NOT in provision/packages.txt)"
            gaps=$((gaps + 1))
          fi
        else
          printf '%-44s %-34s %s\n' "$rel" "$p" "unowned file in sysroot ($want)"
          gaps=$((gaps + 1))
        fi
      else
        printf '%-44s %-34s %s\n' "$rel" "$p" "NOT PROVIDED"
        gaps=$((gaps + 1))
      fi
    done
  done < <(grep -E '^Exec[A-Za-z]*=' "$unit")
done < <(find "$repo/overlay/etc/systemd/system" -type f \
           \( -name '*.service' -o -name '*.conf' \) -print0 | sort -z)

echo
if [ -z "$sysroot" ]; then
  echo "check-execstart: overlay half only (no --sysroot): package-provided paths cannot be resolved"
fi
echo "check-execstart: $gaps gap(s)"
[ "$gaps" -eq 0 ]
