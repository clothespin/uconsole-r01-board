# Gaps — found while building this repo, reported, not fixed

> **2026-11-27**: this repo became `uconsole-r01-board`; the Arch package lists moved to `uconsole-r01-rootfs-arch` (as did `scripts/check-execstart.sh`). Entries that name `provision/packages.txt`, `provision/packages.lock`, or that script, refer to the file in that repo. Entries unchanged.
>
> 2026-11-27: operator decided the panel console: kernel's console with a login on tty1 (what the card runs) and no kmscon. `etc/kmscon/kmscon.conf` removed from overlay; console font, Unicode map and `/etc/vconsole.conf` added (image builder copied them into images from lab tree before this).
>
> 2026-12-02: kmscon is back as an option, off by default (publish plan D43): `etc/kmscon/kmscon.conf` returns, and `console=kmscon` in `uconsole.txt` on the card's FAT partition turns it on (README "uconsole.txt").

Here, the brief is to surface gaps and not close them (a gap closed by guesswork is a fact lost). Each entry: what the command printed, what it means, who can decide. Nothing fixed here by this commit.

Check that produces G1-G3:
```
scripts/check-execstart.sh --sysroot <provisioned rootfs with overlay applied>
```
Latest run (2026-11-27, lab provisioned rootfs: 208 package dirs in `var/lib/pacman/local`): **2 gaps** (reproduced in full below)

## G1 - closed (vendor display daemon no longer shipped)

`devterm-r01-dispfd-daemon.service` was running `/usr/local/bin/r01-dispfd-daemon.elf` (vendor userspace binary this repo may not carry). Unit left the overlay in `a0a4b96`; nothing here starts the daemon. (Lab card has the binary under `/usr/local/bin`, it came with the captured base rootfs, not from this repo.)

## G2 - closed (`gpsd` installed as a package)

Closed on 2026-11-28: `uconsole-r01-rootfs-arch`'s provisioner installs `provision/packages.txt` which lists `gpsd` (its first build installed all 30 listed packages; `check-rootfs.py`: "packages: 30/30"). The gap, as measured in the lab's captured root filesystem:

Measured in the provisioned rootfs: `usr/bin/gpsd` -> `ABSENT`. It's in neither `provision/packages.lock` nor the install line in the lab's provisioning script (`pk -S --noconfirm --needed ... iwd bluez bluez-utils openssh vim nano tmux which sudo alsa-utils alsa-ucm-conf usbutils e2fsprogs dosfstools terminus-font fbset less procps-ng iproute iputils wget curl base-devel git`).

Installed on the card out of band (by an installer script). Overlay `gpsd.service.d/10-uconsole-4g.conf` runs `/usr/bin/gpsd`. Without it, an image built from this repo's inputs has a GNSS stack that can't start.

`provision/packages.txt` has gpsd under `[units]` (requirement as measured; gap is on the provisioning side - the lab script) plus a decision: `provision.sh`/`mkrootfs.sh` don't exist in this repo yet (that's the `provision` CI job).

`clatd` was the other half of this entry until the data path became RNDIS-only: `clatd.service`, `clat-setup.py`, `clat-preclean.sh` gone, nothing needs the package. (Never needed for the reason given at the time: measured 2026-11-27, the SIM's APN is dual-stack and RNDIS firmware sends IPv4 through it untranslated; the IPv6-only bearer was the modem's built-in default profile.)

How the card has `gpsd` today: `uconsole-r01-image-arch` lays `vendor/rootfs-extras.tar.zst` in the image (files taken out of the `gpsd`, `libgpiod`, `iw`, `parted`, `bluez-libs` packages). Measured on card 2026-11-27: `/usr/bin/gpsd`, `gpspipe`, `gpioset`, `iw` exist and are owned by no package (pacman neither knows nor updates them). See G9.

## G3 - closed (`ssh-watch.service` no longer ships)

Dropped 2026-11-27 with the note it pointed to (sampler from sshd investigation; script never in any repo's shipped files; not enabled on card; diagnostics are an optional set not part of the default image). `ExecStart` check in `uconsole-r01-rootfs-arch` run against the first root filesystem built by its provisioner reported this unit as its one gap. Original entry:

`overlay/etc/systemd/system/ssh-watch.service` has `ExecStart=/usr/lib/uconsole-r01/ssh-watch.sh`. That path exists nowhere (not lab captured rootfs, not provisioned rootfs, not this overlay). Card runs the lab tree's own `ssh-watch.sh` (installed by the card writer), which is why it's not in the captured rootfs (like `r01-console-unblank.sh`).

`Restart=always` + `RestartSec=5` => restart loop, sampling nothing. Cheapest correct fix: copy lab `ssh-watch.sh` into `overlay/usr/lib/uconsole-r01/` (script the device actually runs; lab's copy is authoritative) or drop unit. 2026-11-27 still open: it's a diagnostic from the sshd investigation (whether diagnostics ship at all decided separately: optional set not default image).

## G4 - closed (`qmicli` no longer needed, data path is RNDIS)

This entry recorded that `overlay/usr/lib/uconsole-r01/4g-data.sh` and `4g-watchdog.sh` called `qmicli` (package `libqmi`), invisible to `ExecStart`-shaped check; provisioned rootfs had none (`usr/bin/qmicli` -> `ABSENT`).

The module now runs ClockworkPi's RNDIS firmware (1e0e:9011) which does PDP, NAT and dual-stack DHCP itself, so QMI data path and 464XLAT CLAT were removed from this repo: nothing calls `qmicli`, `clatd`, `tayga` or `nft`. The gap the check couldn't see no longer exists. `4g-assist.py` speaks QMI (to give the GNSS engine an orbit file) with its own few dozen lines of framing on `/dev/sim7600/qmi`, not through `libqmi`.

## G5 - closed (package list moved with the provisioner)

Closed 2026-11-28: `provision/packages.*` moved to `uconsole-r01-rootfs-arch` with the provisioner (`provision/provision.sh`, `scripts/mkrootfs.sh`). Each build there records the versions it installed (`.packages`) and the package files themselves; `packages.lock` remains the record of the lab card it was transcribed from. The gap as it stood:

`provision/packages.lock` is the 199-package record of the provisioned rootfs (its `var/lib/pacman/local`) transcribed once. No script in this repo regenerates it and `provision` CI job wants "resolve and compare against the lock". Writing the generator requires the provisioning script (`provision.sh`/`mkrootfs.sh`) that doesn't exist here yet. Until then: record with a stated source, not a checked artifact.

## G6 - lab generator and repo design disagree about the `ap6256/` firmware copies

Repo design says vendor's `ap6256/` copies must not ship (different image, unreachable name) and are gone from lab's captured rootfs. Measured 2026-11-23: still there (`usr/lib/firmware/ap6256/brcmfmac43456-sdio.bin`, `nvram_ap6256.txt`) and lab's image generator still copies both into the image. This repo ships the 3 vendor files and nothing else (design side of the disagreement). Generator isn't this repo's file, so this disagreement is reported here: **card currently carries bytes this repo doesn't ship; an image built from repo inputs will differ from the card in `/usr/lib/firmware/ap6256/`.**

## G7 - two overlay paths are Arch base-image enablement, not device work

`overlay/etc/systemd/system/multi-user.target.wants/remote-fs.target` and `overlay/etc/systemd/system/sockets.target.wants/systemd-userdbd.socket` are symlinks dated `Aug 26 11:28` - base image (before any uConsole work; measured with `ls -la` on the lab tree, where every other file in the overlay is dated Nov 17-22). They're in the overlay because the captured tree has them (and shipping them kept the overlay exactly equal to that tree while `tests/run-tests.sh` T4 still compared against it). Not ours (`remote-fs.target` unexplained by the earlier inventory of what this project installs on the device - open question there, guessed `uconsole-4g-power.service`, which it isn't). Base-image upgrade might make them redundant.

## G8 - closed (`gpsd` package installed => `etc/default/gpsd` configures it)

Closed with G2, 2026-11-28. The gap as it stood:

`overlay/etc/default/gpsd` (339B, `Nov 21 13:56`) is this project's gpsd config not a distro default (`gpsd` package not in provisioned rootfs at all (G2), so nothing else could have written it). Harmless today (gpsd ignores a config it isn't running) and load bearing the moment G2 is fixed.

## G9 - closed (three packages in the package list)

Closed 2026-11-28: `uconsole-r01-rootfs-arch`'s `provision/packages.txt` lists `libgpiod`, `iw`, `logrotate` (with `gpsd`, `parted`, `python`), build installs them as packages. The gap as it stood:

`scripts/check-execstart.sh` only reads `Exec*=` lines (can't see what scripts call). Found by grep 2026-11-27, checked against `provision/packages.txt`, `packages.lock`, card:

| needs | used by | `packages.txt`/`.lock` | on card |
|---|---|---|---|
| `gpioset` (`libgpiod` v2 syntax) | `4g-power.sh`, 6 other scripts - without it, can't power the module | no/no | `/usr/bin/gpioset`, owned by no package (G2) |
| `iw` | `wifi-power.sh` | no/no | `/usr/bin/iw`, owned by no package (G2) |
| `logrotate` | `etc/logrotate.d/uconsole-gnss` | no/no | not installed (3 logs it names never rotated) |

Image provisioned from `packages.txt` alone would have a 4G stack that can't power the module. Fix belongs with provisioner (G5): 3 names go into `packages.txt` when the consuming script exists (arrive as packages).

## G10 - units and scripts that only make sense on the lab bench still ship

About 27 of the overlay's files are measurement tools (`gnss-soak`, `gnss-bisect`, `power-sweep`, `s2idle-test`, `gnss-boot-watch.service` ...), 14 of them referenced by nothing. Decision 2026-11-26: optional set, status and on/off commands only in default image. Not done.

## Check's output, last run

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
