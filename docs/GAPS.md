# Gaps — found while building this repo, reported and not fixed

> **2026-11-27.** This repository became `uconsole-r01-board` and the Arch package lists moved to
> `uconsole-r01-rootfs-arch`, together with `scripts/check-execstart.sh`. Where an entry below
> names `provision/packages.txt`, `provision/packages.lock` or that script, it means the file in
> that repository. The entries themselves are unchanged.
>
> The same day the operator settled the panel console: the kernel's console with a login on tty1,
> which is what the card runs, and no kmscon. `etc/kmscon/kmscon.conf` left the overlay, and the
> console font, its Unicode map and `/etc/vconsole.conf` came in (they were copied into images by
> the image builder from the lab tree until then).

The brief here is to surface gaps, not to close them: a gap closed by guesswork is a fact lost. Each
entry below is what a command printed, what it means, and who can decide it. Nothing here is fixed
by this commit.

Re-run the check that produces G1–G3:

```
scripts/check-execstart.sh --sysroot <provisioned rootfs with overlay applied>
```
Last run (2026-11-27) against the lab's provisioned rootfs (208 package dirs under
`var/lib/pacman/local`): **2 gaps**, reproduced in full at the bottom.

## G1 — closed: the vendor display daemon is no longer shipped

This entry recorded that `devterm-r01-dispfd-daemon.service` ran `/usr/local/bin/r01-dispfd-daemon.elf`,
a vendor userspace binary this repo may not carry. The unit left the overlay in `a0a4b96`; nothing
here starts the daemon any more. (The lab card still has the binary under `/usr/local/bin`: it came
with the captured base rootfs, not from this repo.)

## G2 — closed: `gpsd` is installed as a package

Closed 2026-11-28: `uconsole-r01-rootfs-arch`'s provisioner installs its `provision/packages.txt`,
which lists `gpsd`, and its first build installed all 30 listed packages (`check-rootfs.py`:
"packages: 30/30"). What follows is the gap as it was measured on the lab's captured root
filesystem.

Measured in the provisioned rootfs: `usr/bin/gpsd` → `ABSENT`; the package appears in neither
`provision/packages.lock` nor the install line of the lab's provisioning script
(`pk -S --noconfirm --needed … iwd bluez bluez-utils openssh vim nano tmux which sudo
alsa-utils alsa-ucm-conf usbutils e2fsprogs dosfstools terminus-font fbset less procps-ng
iproute iputils wget curl base-devel git`).

It was installed on the card out of band, by an installer script, and the overlay's
`gpsd.service.d/10-uconsole-4g.conf` executes `/usr/bin/gpsd`. Without it, an image built
from this repo's inputs has a GNSS stack that cannot start.

`provision/packages.txt` lists gpsd under `[units]` — that is the requirement as measured,
and the gap is on the provisioning side (the lab script), plus a decision:
`provision.sh`/`mkrootfs.sh` do not exist in this repo yet (they are the `provision` CI
job's job).

`clatd` was the other half of this entry until the data path became RNDIS-only: `clatd.service`,
`clat-setup.py` and `clat-preclean.sh` are gone and nothing needs the package. (It was never
needed for the reason given at the time: measured 2026-11-27, the SIM's own APN is dual-stack and
the RNDIS firmware sends IPv4 through it untranslated; the IPv6-only bearer was the modem's
built-in default profile.)

How the card has `gpsd` today: `uconsole-r01-image` lays `vendor/rootfs-extras.tar.zst` into the
image - files taken out of the `gpsd`, `libgpiod`, `iw`, `parted` and `bluez-libs` packages.
Measured on the card 2026-11-27: `/usr/bin/gpsd`, `gpspipe`, `gpioset` and `iw` exist and are
owned by no package, so `pacman` neither knows nor updates them. See G9.

## G3 — closed: `ssh-watch.service` no longer ships

Dropped on 2026-11-27 together with the note it pointed at. It was a sampler from the sshd
investigation, its script was never in any repository's shipped files, the card does not have the
unit enabled, and diagnostics are an optional set rather than part of the default image. The
ExecStart check in `uconsole-r01-rootfs-arch`, run against the first root filesystem built by its
provisioner, reported this unit as its one remaining gap. The original entry follows.


`overlay/etc/systemd/system/ssh-watch.service` has `ExecStart=/usr/lib/uconsole-r01/ssh-watch.sh`.
That path exists nowhere: not in the lab's captured rootfs, not in the provisioned rootfs, not in
this overlay. The script that the card runs is the lab tree's own `ssh-watch.sh`, installed to the
device by the card writer, which is why the captured rootfs never had it (the same shape as
`r01-console-unblank.sh`).

`Restart=always` + `RestartSec=5` means the unit sits in a restart loop, sampling nothing. Cheapest
correct fix: copy the lab's `ssh-watch.sh` into `overlay/usr/lib/uconsole-r01/` (it is the script
the device actually runs, and the lab's copy is authoritative) or drop the unit. Still open on
2026-11-27: it is a diagnostic from the sshd investigation, and whether diagnostics ship at all is
being decided separately (the decision: an optional set, not the default image).

## G4 — closed: `qmicli` is no longer needed, the data path is RNDIS

This entry recorded that `overlay/usr/lib/uconsole-r01/4g-data.sh` and `4g-watchdog.sh` called
`qmicli` (package `libqmi`), invisible to the `ExecStart`-shaped check, and that the provisioned
rootfs had none (`usr/bin/qmicli` → `ABSENT`).

The module now runs ClockworkPi's RNDIS firmware (1e0e:9011), which does PDP, NAT and dual-stack
DHCP itself, so the QMI data path and the 464XLAT CLAT were removed from this repo: nothing calls
`qmicli`, `clatd`, `tayga` or `nft` any more. The gap the check could not see no longer exists.
`4g-assist.py` does speak QMI - to give the GNSS engine an orbit file - but with its own few
dozen lines of framing on `/dev/sim7600/qmi`, not through `libqmi`.

## G5 — closed: the package list moved with the provisioner

Closed 2026-11-28: `provision/packages.*` moved to `uconsole-r01-rootfs-arch` with the provisioner
(`provision/provision.sh`, `scripts/mkrootfs.sh`). Every build there records the versions it
installed (`.packages`) and the package files themselves; `packages.lock` stays the record of the
lab card it was transcribed from. The gap as it stood:

`provision/packages.lock` is the 199-package record of the provisioned rootfs (its
`var/lib/pacman/local`), transcribed once. There is no script in this repo that regenerates it, and
the `provision` CI job wants "resolve and compare against the lock". Writing that generator
needs the provisioning script (`provision.sh`/`mkrootfs.sh`), which does not exist here yet. Until
then the lock is a record with a stated source, not a checked artifact.

## G6 — the lab generator and the repository design disagree about the `ap6256/` firmware copies

The repository design says the vendor's `ap6256/` copies must not ship (different image,
unreachable name), and that they are gone from the lab's captured rootfs. Measured 2026-11-23: they
are still there — `usr/lib/firmware/ap6256/brcmfmac43456-sdio.bin` and `nvram_ap6256.txt` — and the
lab's image generator still copies both into the image. This repo ships the three vendor files and
nothing else, which is the design's side of the disagreement. The generator is not this repo's
file, so the disagreement is reported here: **the card currently carries bytes this repo does not
ship, and an image built from the repo's inputs will differ from the card in
`/usr/lib/firmware/ap6256/`.**

## G7 — two overlay paths are Arch base-image enablement, not device work

`overlay/etc/systemd/system/multi-user.target.wants/remote-fs.target` and
`overlay/etc/systemd/system/sockets.target.wants/systemd-userdbd.socket` are symlinks dated
`Aug 26 11:28` — the base image, before any uConsole work (measured with `ls -la` on the lab tree;
every other file in the overlay carries a Nov 17–22 timestamp). They are in the overlay because the
captured tree has them, and shipping them kept the overlay exactly equal to that tree while
`tests/run-tests.sh` T4 still compared against it. They are not ours; `remote-fs.target` in particular is
unexplained by anything in the earlier inventory of what this project installs on the device, which
recorded it as an open question and guessed it might be `uconsole-4g-power.service` (it is not). A
base-image upgrade may make them redundant.

## G8 — closed: the `gpsd` package is installed, so `etc/default/gpsd` configures it

Closed 2026-11-28 with G2. The gap as it stood:

`overlay/etc/default/gpsd` (339 B, dated `Nov 21 13:56`) is this project's gpsd configuration, not a
distro default — the `gpsd` package is not in the provisioned rootfs at all (G2), so nothing else
could have written it. It is harmless today (gpsd ignores a config it is not running), and it
becomes load-bearing the moment G2 is fixed.

## G9 — closed: the three packages are in the package list

Closed 2026-11-28: `uconsole-r01-rootfs-arch`'s `provision/packages.txt` lists `libgpiod`, `iw` and
`logrotate` (with `gpsd`, `parted` and `python`), and its build installs them as packages. The gap
as it stood:

`scripts/check-execstart.sh` only reads `Exec*=` lines, so it cannot see what a script calls.
Found by grep on 2026-11-27, and checked against `provision/packages.txt`, `packages.lock` and the
card:

| needs | used by | in `packages.txt` / `.lock` | on the card |
|---|---|---|---|
| `gpioset` (`libgpiod`, v2 syntax) | `4g-power.sh` and six other scripts - without it the module cannot be powered | no / no | `/usr/bin/gpioset`, owned by no package (G2) |
| `iw` | `wifi-power.sh` | no / no | `/usr/bin/iw`, owned by no package (G2) |
| `logrotate` | `etc/logrotate.d/uconsole-gnss` | no / no | not installed: the three logs it names are never rotated |

An image provisioned from `packages.txt` alone would have a 4G stack that cannot power its module.
The fix belongs with the provisioner (G5): the three names go into `packages.txt` when the script
that consumes it exists, so that they arrive as packages.

## G10 — units and scripts that only make sense on the lab bench still ship

About 27 of the overlay's files are measurement tools (`gnss-soak`, `gnss-bisect`, `power-sweep`,
`s2idle-test`, `gnss-boot-watch.service` and so on); 14 of them are referenced by nothing. A decision
of 2026-11-26 moves them to an optional set and keeps only the status and on/off commands in
the default image. Not done yet.

## The check's output, last run

```
UNIT                                         PATH                               PROVIDED-BY
----                                         ----                               -----------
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
etc/systemd/system/uconsole-4g-assist.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-4g-assist.service /usr/lib/uconsole-r01/4g-assist.py overlay
etc/systemd/system/uconsole-4g-data.service  /usr/lib/uconsole-r01/4g-data.sh   overlay
etc/systemd/system/uconsole-4g-data.service  /usr/lib/uconsole-r01/4g-data.sh   overlay
etc/systemd/system/uconsole-4g-gps.service   /usr/bin/python3                   package python
etc/systemd/system/uconsole-4g-gps.service   /usr/lib/uconsole-r01/4g-gps-enable.py overlay
etc/systemd/system/uconsole-4g-power.service /usr/lib/uconsole-r01/4g-power.sh  overlay
etc/systemd/system/uconsole-4g-power.service /bin/sh                            package bash (base, in packages.lock)
etc/systemd/system/uconsole-4g-power.service /usr/lib/uconsole-r01/4g-power.sh  overlay
etc/systemd/system/uconsole-4g-watchdog.service /usr/lib/uconsole-r01/4g-watchdog.sh overlay
etc/systemd/system/uconsole-battery-log.service /usr/lib/uconsole-r01/battery-log.sh overlay
etc/systemd/system/uconsole-gnss-accept.service /usr/bin/r01-gnss-gate             overlay
etc/systemd/system/uconsole-gnss-recover.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-gnss-recover.service /usr/lib/uconsole-r01/4g-gps-recover.py overlay
etc/systemd/system/uconsole-gnss-soak.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-gnss-soak.service /usr/lib/uconsole-r01/gnss-soak.py overlay
etc/systemd/system/uconsole-gnss-watch.service /usr/bin/python3                   package python
etc/systemd/system/uconsole-gnss-watch.service /usr/lib/uconsole-r01/gnss-watch.py overlay
etc/systemd/system/uconsole-link-dns.service /usr/lib/uconsole-r01/link-dns.sh  overlay
etc/systemd/system/uconsole-map-cache.service /usr/bin/r01-map                   overlay
etc/systemd/system/uconsole-wifi-power.service /usr/lib/uconsole-r01/wifi-power.sh overlay

check-execstart: 2 gap(s)
```
