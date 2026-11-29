# Overlay

The configuration that turns a plain Arch ARM rootfs into a working Pyra: display, lid and power
handling, Wi-Fi, charging, the modem, the nubs, services. Files live here at their absolute paths and are
copied onto the device as is.

```
overlay/etc/X11/xorg.conf.d/10-pyra.conf          X on the framebuffer device (omapdrm with the TILER rotation)
overlay/etc/systemd/logind.conf.d/pyra.conf       lid switch ignored: suspend hangs on this kernel
overlay/etc/systemd/system/pyra-*.service         charger input limit, modem on/off, Wi-Fi, clock
overlay/etc/systemd/system/pyrainput.service      the input daemon as in PyraOS: nubs as a mouse, the Fn layer of
                                                  the keyboard, a gamepad (funkeymonkey + pyrainput; the packages
                                                  come from `make packages`)
overlay/etc/pyrainput.cfg                         what the nubs do, speed and dead zones (`systemctl reload pyrainput`)
overlay/etc/wpa_supplicant/wpa_supplicant-wlan0.conf.tmpl   Wi-Fi (rendered from secrets)
overlay/usr/local/sbin/                           helper scripts used by the services
overlay/usr/share/X11/xkb/symbols/pyra            keyboard layout of the Pyra (from PyraOS, MIT, © Pyra Dev)
```

## Secrets

Files ending in `.tmpl` contain placeholders. They are rendered by `tools/render-overlay.py` from
`secrets/pyra.env` (git-ignored; see `secrets/pyra.env.example`) into `out/overlay/`:

```sh
make overlay        # render
make apply          # render and push to the running Pyra over ssh (root), then daemon-reload
make lint           # fails if a placeholder has no value or a secret has leaked into overlay/
```

Edit here, `make apply`, check the device, commit. The device is never edited by hand.
