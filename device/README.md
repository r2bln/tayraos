# Scripts that run on the device

These scripts run **on the Pyra** (as root). They are how the running system of 2026-11-29 was
brought from the base image to the desktop, in this order:

| Script | What it does |
|---|---|
| `upgrade-online.sh` | `pacman -Syu` + XFCE from a local mirror of a locked package set, with `systemd` pinned to 257 (the last line that runs on kernel 5.6) and the official `openssl-3` kept for it |
| `post-setup.sh` | X, autologin user, NetworkManager, Bluetooth, sshd; removes the bootstrap tools. Reads `/root/tayraos.env` for `WIFI_SSID`, `WIFI_PSK`, `USER_PASSWORD` |
| `build-bwrap.sh` | Rebuilds bubblewrap 0.13.1 with `-Dassume_kernel=5.6.0`: the Arch build calls `mount_setattr()` (kernel ≥ 5.12) and every GTK program aborts on its first icon without it |
| `finalize-desktop.sh` | Drops the temporary workaround, restarts LightDM, takes a screenshot |
| `net-switch.sh` | One-off: hand Wi-Fi over to NetworkManager (which did not work with a hidden SSID on wl18xx; the simple supplicant is what the overlay uses) |

They are kept as the record of that day and as the basis for the offline desktop stage of the
build. Everything they configured permanently lives on as `overlay/`.
