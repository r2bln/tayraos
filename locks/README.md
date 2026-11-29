# Locks

Everything the build takes from outside is pinned here by hash. A different version of any input
is a change to these files, reviewed like code.

| File | What it pins | Used by |
|---|---|---|
| `inputs.lock.json` | The base rootfs snapshot (an OCI image pulled by digest), the two Pyra kernels, U-Boot, the vanilla kernel for the QEMU tests | `make fetch`, `build/build-rootfs.sh`, `test/qemu/build-kernel.sh` |
| `packages-<date>.tsv` | A set of Arch ARM packages: repository, name, version, file, sha256 | the desktop stage (`build/fetch.py --packages`) |

`build/fetch.py` is the only thing that downloads: it verifies every file against the lock and
fails on any difference. `make verify` re-checks what is already in `downloads/`.

## Refreshing

1. Edit the lock: a new digest or URL in `inputs.lock.json`, or a new `packages-<date>.tsv`
   produced from the package set you want (`tools/repodb.py show/fetch` helps to get names,
   versions and checksums from the mirror).
2. `make fetch` — it fails if the network serves something other than what the lock says.
3. Build and test; the diff of the lock is the reviewable record of the change.

## Not in the lock yet

- Bluetooth firmware `TIInit_11.8.32.bts` is not in linux-firmware; it comes from the PyraOS
  package `pyra-firmware` (dev.pyra-handheld.com, Texas Instruments license).
- `test/qemu/mirror/` is committed as is (11 MiB): a frozen copy of the repository databases and
  one signed package, checked by `test/qemu/mirror/SHA256SUMS`.
