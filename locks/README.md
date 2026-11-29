# Locks

Everything the build takes from outside is pinned here by hash. A different version of any input
is a change to these files, reviewed like code.

| File | What it pins | Used by |
|---|---|---|
| `inputs.lock.json` | The base rootfs snapshot (an OCI image pulled by digest), the two Pyra kernels, U-Boot, the vanilla kernel for the QEMU tests | `make fetch`, `build/build-rootfs.sh`, `test/qemu/build-kernel.sh` |
| `inputs.lock.json`, section `git` | The upstream repositories of the Pyra input daemon — funkeymonkey and funkeymonkey-pyrainput — pinned by commit. A commit id is itself a hash of the tree and of the whole history behind it; `fetch.py` clones them into `downloads/git/` and fails on any local difference | `make packages` (`build/build-packages.sh`) |
| `packages-<date>.tsv` | A set of Arch ARM packages: repository, name, version, file, sha256 | the desktop stage (`build/fetch.py --packages`) |
| `../manifests/packages.sha256` | The packages built from the locked sources. The same sources in the same container give the same bytes, so a difference means the toolchain moved | `make packages`, `make verify`, the `packages` job in CI |

`build/fetch.py` is the only thing that downloads: it verifies every file against the lock and
fails on any difference. Cloning is transport only — no hook or repository setting of the clonee
is carried over — and nothing downloaded is run on the host. `make verify` re-checks what is
already in `downloads/`.

## Refreshing

1. Edit the lock: a new digest or URL in `inputs.lock.json`, a new commit id in its `git` section,
   or a new `packages-<date>.tsv` produced from the package set you want (`tools/repodb.py show/fetch`
   helps to get names, versions and checksums from the mirror).
2. `make fetch` — it fails if the network serves something other than what the lock says.
3. Build and test; the diff of the lock is the reviewable record of the change. A new commit of a
   built package gives other bytes: refresh `manifests/packages.sha256` with `make manifests` and
   review that difference together with the lock.

## Not in the lock yet

- Bluetooth firmware `TIInit_11.8.32.bts` is not in linux-firmware; it comes from the PyraOS
  package `pyra-firmware` (dev.pyra-handheld.com, Texas Instruments license).
- `test/qemu/mirror/` is committed as is (11 MiB): a frozen copy of the repository databases and
  one signed package, checked by `test/qemu/mirror/SHA256SUMS`.
