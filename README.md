# Tayra OS

> Keeping the fire.

**Tayra OS** is an Arch Linux-based distribution with an XFCE desktop, built for the [Pyra](https://pyra-handheld.com/) handheld. The name is a blend of *taiga* and *Pyra*: warmth in the cold.

> Tayra OS is an independent project based on Arch Linux. It is not affiliated with or endorsed by Arch Linux or DragonBox.

## Features

- Arch Linux base with a rolling-release model
- XFCE desktop tuned for a small screen and a physical keyboard
- Pyra-specific configuration: display, input, power management
- Dark theme: pine green and snow-blue with ember-orange accents
- Lightweight defaults to save battery

## Status

Early development. Expect breaking changes. Not recommended as a daily driver yet.

What works today (2026-11-29, tested on a Pyra with the CPU board V5.3):

- The base image builds from pinned inputs, boots from the SD card and is verified in QEMU on every change.
- On the device: current Arch ARM packages with systemd kept at 257 (the last release line that runs on the Pyra's kernel 5.6),
  XFCE with autologin, Wi-Fi (a hidden SSID included), ssh, Bluetooth, charging from the USB cable, the modem powered on.
- The input system of PyraOS: its daemon (funkeymonkey + pyrainput) is built from the upstream sources, pinned by
  commit, into Arch packages that come out byte-identical on every build. The nubs are a mouse — in Tayra OS the
  right nub moves the pointer (swapped from PyraOS in `overlay/etc/pyrainput.cfg`), the left one clicks and scrolls,
  a nub click is a mouse button; keys pass as they are and with the shoulder button L2 (Fn) come
  out as the Fn layer the `pyra` keyboard layout maps; the d-pad and A/B/X/Y are also a gamepad.
  Checked on the device with emulated devices (`make test-input`, 24 checks that follow the nub configuration).
- Not done yet: the desktop stage as part of the image build (it was assembled on the device — see `device/`),
  audio, suspend, a kernel of our own.

The full record of what was found and fixed on the way is in [docs/history](docs/history/2026-11-29-pyra-arch-report.md) (Russian).

## Hardware

| Device | Status |
|---|---|
| Pyra (OMAP5 / ARMv7) | Target |

> Check the architecture and kernel details for your Pyra revision and adjust this table.

## Installation

1. Download the latest image from the [Releases](../../releases) page.
2. Write it to a microSD card:

   ```sh
   sudo build/write-card.sh /dev/sdX          # checks the card, writes, reads back and compares sha256
   ```

   or plainly `sudo dd if=tayraos-*.img of=/dev/sdX bs=4M status=progress conv=fsync`.

3. Insert the card into the Pyra and boot.

## Building from source

The build runs in a container. The host needs only `git`, `make`, `python3` and `docker`
(membership of the `docker` group is enough: no root, nothing installed on the host).

```sh
git clone https://github.com/r2bln/tayraos.git
cd tayraos
./build.sh          # = make image: out/tayraos-<id>-f2fs.img and out/tayraos-<id>-ext4.img
make test           # cross-compile the test kernels, build the images, boot them in QEMU (t1…t7)
make verify         # inputs against the lock, images against out/SHA256SUMS
```

What the Arch ARM repositories lack is built from source the same way — pinned sources, the same
container, packages that come out byte-identical:

```sh
make packages       # out/packages/*.pkg.tar.zst: funkeymonkey, funkeymonkey-pyrainput (the input daemon)
make install        # push them onto the running Pyra and install with pacman -U
make test-input     # on the running Pyra: emulated nub, keyboard and buttons through the daemon to the X server
```

Every input is pinned by hash in `locks/` ([how to refresh](locks/README.md)). The main image has an
ext4 `/boot` and an f2fs root — the layout of PyraOS; the kernel #1 PyraOS ships forces an f2fs root.
The backup image is a single ext4 partition.

### Repository layout

```
build/      fetch.py (inputs by lock), build-rootfs.sh, make-disk.sh, write-card.sh, verify-card.sh,
            build-packages.sh (what is built from source: the input daemon)
locks/      inputs.lock.json, packages-<date>.tsv — everything the build takes from outside, by hash
manifests/  file trees of the last verified build and the checksums of the built packages:
            `make manifests` refreshes them, so any change a rebuild introduces shows up as a diff in review
overlay/    the configuration of a working Pyra (display, lid, Wi-Fi, charging, modem, nubs); templates for secrets
device/     scripts that run on the device (how the desktop was assembled on 2026-11-29)
test/qemu/  boot tests of the finished images in QEMU
test/input/ the input daemon on the real device: emulated nub, keyboard and buttons must reach the X server
uart/       the serial console helper and its protocol test
tools/      repository/package helpers, ssh and screenshot tools, overlay rendering
docs/       history: the full report of the first two days
```

Secrets (Wi-Fi, passwords, the address of your device) never enter git: copy
`secrets/pyra.env.example` to `secrets/pyra.env` and fill it in; `make apply` renders `overlay/`
with it and pushes the result onto the Pyra over ssh.

## Default software

- Desktop: XFCE
- Browser: _TBD_
- Terminal: _TBD_
- File manager: Thunar

## Releases

Release codenames follow Siberian rivers:

| Version | Codename |
|---|---|
| 0.1 | Angara |
| 0.2 | Lena |
| 0.3 | Yenisei |

## Contributing

Issues and pull requests are welcome. Please describe your Pyra hardware revision when reporting bugs.

## License

_TBD_ (for example, MIT for project scripts; packages keep their upstream licenses).

## Credits

- [Arch Linux](https://archlinux.org/) / Arch Linux ARM
- [XFCE](https://xfce.org/)
- [DragonBox Pyra](https://pyra-handheld.com/)
