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

## Hardware

| Device | Status |
|---|---|
| Pyra (OMAP5 / ARMv7) | Target |

> Check the architecture and kernel details for your Pyra revision and adjust this table.

## Installation

1. Download the latest image from the [Releases](../../releases) page.
2. Write it to a microSD card:

   ```sh
   sudo dd if=tayra-os.img of=/dev/sdX bs=4M status=progress conv=fsync
   ```

3. Insert the card into the Pyra and boot.

## Building from source

```sh
git clone [https://github.com/](https://github.com/)<user>/tayra-os.git
cd tayra-os
./build.sh
```

Requirements: an Arch Linux or Arch ARM environment, `base-devel`, `git`.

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
