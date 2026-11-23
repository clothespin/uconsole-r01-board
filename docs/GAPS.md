# Gaps — found while building this repo, reported and not fixed

R3's brief is to surface gaps, not to close them: a gap closed by guesswork is a fact lost. Each
entry below is what a command printed, what it means, and who can decide it. Nothing here is fixed
by this commit.

Re-run the check that produces G1–G3:

```
scripts/check-execstart.sh --sysroot <provisioned rootfs with overlay applied>
```
Last run (2026-11-23) against the lab's provisioned rootfs (`$HOME/projects/uconsole-r01-arch/export`, 199
package dirs under `var/lib/pacman/local`): **4 gaps**, reproduced in full at the bottom.

## G1 — `devterm-r01-dispfd-daemon.service` runs a binary this repo may not ship

`overlay/etc/systemd/system/devterm-r01-dispfd-daemon.service` has
`ExecStart=/usr/local/bin/r01-dispfd-daemon.elf`. The ELF is a **vendor userspace binary**: it is
installed on the card by the lab's `scripts/overlay_rootfs.sh` from
`harvest/userspace/r01-dispfd-daemon.elf`, it belongs to no package, and `audit-licence.md` row 18
puts vendor userspace at *do-not-ship*. `design-repos.md` §2.3 additionally forbids any binary in
this repo other than the three firmware files.

So with the overlay applied to a freshly provisioned rootfs, the unit fails at start: the binary is
absent. What this breaks is the display daemon (screen blanking/power control on the panel), not
boot.

Decision needed, and it is not this repo's to make: either V1 drops the unit (and the panel keeps
whatever the kernel's fb driver gives it), or the daemon's provenance is resolved to a
redistributable form (a licence, or a user-supplied blob at install time). Until then, the honest
status of an image built from this repo is "no dispfd daemon".

## G2 — `gpsd` and `clatd` are needed, and are in neither `provision.sh` nor the provisioned rootfs

Measured: `export/usr/bin/gpsd` and `export/usr/bin/clatd` → `ABSENT`; both packages appear in
neither `provision/packages.lock` (199 packages) nor the install line in the lab's
`scripts/provision.sh` (`pk -S --noconfirm --needed … iwd bluez bluez-utils openssh vim nano tmux
which sudo alsa-utils alsa-ucm-conf usbutils e2fsprogs dosfstools terminus-font fbset less
procps-ng iproute iputils wget curl base-devel git`).

They were installed on the card out of band, by an installer script, and the overlay's units depend
on them: `gpsd.service.d/10-uconsole-4g.conf` (`/usr/bin/gpsd`) and `clatd.service`
(`/usr/bin/clatd`, plus `/usr/bin/python3` for `clat-setup.py`). Without them, an image built from
this repo's inputs has a GNSS stack that cannot start and no IPv6 CLAT (so `r01-4g-on` brings up a
link but not the NAT64 path).

`provision/packages.txt` lists both under `[units]` — that is the requirement as measured, and the
gap is on the provisioning side (the lab script), plus a decision: `provision.sh`/`mkrootfs.sh` do
not exist in this repo yet (they are the `provision` CI job's job, §5.2).

## G3 — `ssh-watch.service` ships, its script `ssh-watch.sh` does not

`overlay/etc/systemd/system/ssh-watch.service` has `ExecStart=/usr/lib/uconsole-r01/ssh-watch.sh`.
That path exists nowhere: not in the lab's `rootfs/`, not in the provisioned rootfs, not in this
overlay. The script that the card runs is `$HOME/projects/uconsole-r01-arch/diag/ssh-watch.sh`,
installed to the device by the card writer, which is why `rootfs/` never had it (the same shape as
`r01-console-unblank.sh`, `audit-scaffolding.md` §10).

`Restart=always` + `RestartSec=5` means the unit sits in a restart loop, sampling nothing. Cheapest
correct fix: copy `diag/ssh-watch.sh` into `overlay/usr/lib/uconsole-r01/` (it is the script the
device actually runs, and `diag/` is authoritative) or drop the unit. Not done here because it
would make the overlay differ from the captured `rootfs/` this repo's test compares against, and
that disagreement is a decision, not an edit.

## G4 — `qmicli` is needed by the 4G data path and no unit's `ExecStart` names it

`overlay/usr/lib/uconsole-r01/4g-data.sh` and `4g-watchdog.sh` call `qmicli` (package `libqmi`).
The automated check is blind to it by construction: it reads `Exec*=` lines, and these are shell
helpers, not `ExecStart` binaries. The lab's provisioned rootfs has no `qmicli`
(`export/usr/bin/qmicli` → `ABSENT`), so the same out-of-band install as G2 covers it.

Recorded rather than "fixed" because adding `libqmi` to `packages.txt` would silence a check that
cannot see it anyway — the honest statement is that the check's coverage is `ExecStart`-shaped and
this gap lives just outside it.

## G5 — `packages.lock` has no generator script

`provision/packages.lock` is the 199-package record of the provisioned rootfs
(`export/var/lib/pacman/local`), transcribed once. There is no script in this repo that regenerates
it, and §5.2's `provision` job wants "resolve and compare against the lock". Writing that generator
needs the provisioning script (`provision.sh`/`mkrootfs.sh`), which does not exist here yet. Until
then the lock is a record with a stated source, not a checked artifact.

## G6 — the lab generator and `design-repos.md` disagree about the `ap6256/` firmware copies

`design-repos.md` §2.7 rule 3 says the vendor's `ap6256/` copies must not ship (different image,
unreachable name), and that they are "gone from `rootfs/`". Measured 2026-11-23: they are still
there — `rootfs/usr/lib/firmware/ap6256/brcmfmac43456-sdio.bin` and `nvram_ap6256.txt` — and the
lab's `scripts/overlay_rootfs.sh` still copies both into the image. This repo ships the three files
WBS R3 names and nothing else, which is the design's side of the disagreement. The generator is not
this repo's file (the lab tree is read-only for R3), so the disagreement is reported here: **the
card currently carries bytes this repo does not ship, and an image built from the repo's inputs will
differ from the card in `/usr/lib/firmware/ap6256/`.**

## G7 — two overlay paths are Arch base-image enablement, not device work

`overlay/etc/systemd/system/multi-user.target.wants/remote-fs.target` and
`overlay/etc/systemd/system/sockets.target.wants/systemd-userdbd.socket` are symlinks dated
`Aug 26 11:28` — the base image, before any uConsole work (measured with `ls -la` on the lab tree;
every other file in the overlay carries a Nov 17–22 timestamp). They are in the overlay because the
captured tree has them, and shipping them keeps the overlay exactly equal to that tree, which is
what `tests/run-tests.sh` T4 asserts. They are not ours; `remote-fs.target` in particular is
unexplained by anything in `audit-scaffolding.md`, which recorded it as an open question and
guessed it might be `uconsole-4g-power.service` (it is not). A base-image upgrade may make them
redundant.

## G8 — `etc/default/gpsd` is project-written but the `gpsd` package is not installed

`overlay/etc/default/gpsd` (339 B, dated `Nov 21 13:56`) is this project's gpsd configuration, not a
distro default — the `gpsd` package is not in the provisioned rootfs at all (G2), so nothing else
could have written it. It is harmless today (gpsd ignores a config it is not running), and it
becomes load-bearing the moment G2 is fixed.

## The check's output, last run

```
UNIT                                         PATH                               PROVIDED-BY
----                                         ----                               -----------
etc/systemd/system/clatd.service             /usr/lib/uconsole-r01/clat-preclean.sh overlay
etc/systemd/system/clatd.service             /usr/bin/python3                   package python
etc/systemd/system/clatd.service             /usr/lib/uconsole-r01/clat-setup.py overlay
etc/systemd/system/clatd.service             /bin/sh                            package bash (base, in packages.lock)
etc/systemd/system/clatd.service             /usr/bin/clatd                     NOT PROVIDED
etc/systemd/system/clatd.service             /usr/lib/uconsole-r01/clat-preclean.sh overlay
etc/systemd/system/devterm-r01-dispfd-daemon.service /usr/local/bin/r01-dispfd-daemon.elf unowned file in sysroot (/usr/local/bin/r01-dispfd-daemon.elf)
etc/systemd/system/gnss-boot-watch.service   /bin/sh                            package bash (base, in packages.lock)
etc/systemd/system/gnss-boot-watch.service   /usr/bin/python3                   package python
etc/systemd/system/gnss-boot-watch.service   /usr/lib/uconsole-r01/gnss-port-scan.py overlay
etc/systemd/system/gnss-health.service       /usr/lib/uconsole-r01/gnss-health.sh overlay
etc/systemd/system/gpsd.service.d/10-uconsole-4g.conf /bin/sh                            package bash (base, in packages.lock)
etc/systemd/system/gpsd.service.d/10-uconsole-4g.conf /usr/lib/uconsole-r01/gpsd-device.sh overlay
etc/systemd/system/gpsd.service.d/10-uconsole-4g.conf /bin/sh                            package bash (base, in packages.lock)
etc/systemd/system/gpsd.service.d/10-uconsole-4g.conf /usr/bin/gpsd                      NOT PROVIDED
etc/systemd/system/gpsd.service.d/10-uconsole-4g.conf /usr/lib/uconsole-r01/gpsd-device.sh overlay
etc/systemd/system/ssh-watch.service         /usr/lib/uconsole-r01/ssh-watch.sh NOT PROVIDED
etc/systemd/system/uconsole-4g-data.service  /usr/lib/uconsole-r01/4g-data.sh   overlay
etc/systemd/system/uconsole-4g-data.service  /usr/lib/uconsole-r01/4g-data.sh   overlay
etc/systemd/system/uconsole-4g-gps.service   /usr/bin/python3                   package python
etc/systemd/system/uconsole-4g-gps.service   /usr/lib/uconsole-r01/4g-gps-enable.py overlay
etc/systemd/system/uconsole-4g-power.service /usr/lib/uconsole-r01/4g-power.sh  overlay
etc/systemd/system/uconsole-4g-power.service /usr/lib/uconsole-r01/4g-power.sh  overlay
etc/systemd/system/uconsole-4g-watchdog.service /usr/lib/uconsole-r01/4g-watchdog.sh overlay
etc/systemd/system/uconsole-battery-log.service /usr/lib/uconsole-r01/battery-log.sh overlay
etc/systemd/system/uconsole-gnss-accept.service /usr/bin/r01-gnss-gate             overlay
etc/systemd/system/uconsole-gnss-soak.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-gnss-soak.service /usr/lib/uconsole-r01/gnss-soak.py overlay
etc/systemd/system/uconsole-gnss-watch.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-gnss-watch.service /usr/lib/uconsole-r01/gnss-watch.py overlay
etc/systemd/system/uconsole-link-dns.service /usr/lib/uconsole-r01/link-dns.sh  overlay
etc/systemd/system/uconsole-map-cache.service /usr/bin/r01-map                   overlay
etc/systemd/system/uconsole-wifi-power.service /usr/lib/uconsole-r01/wifi-power.sh overlay

check-execstart: 4 gap(s)
```
