# Agent instructions

## No personal data in this repository — ever

This repository is public. Nothing that identifies the people behind it or their machines goes
into it — not into code, comments, docstrings, documentation, commit messages, CI logs or artifacts:

- names, postal and e-mail addresses;
- account names and nicknames;
- machine and host names; addresses of private services (domains, internal Git servers, NAS);
- IP and MAC addresses of private networks; Wi-Fi names and passwords;
- passwords, keys and tokens.

How to keep it that way:

- Secrets and the address of your device live in `secrets/pyra.env` (git-ignored). The repository
  keeps `*.example` files only, with empty or documentation values.
- In prose and comments write "the build machine", "the device", "the user"; use placeholders
  (`<…>`) or the documentation address ranges (192.0.2.0/24, 198.51.100.0/24, 2001:db8::/32)
  instead of real addresses.
- `make lint` runs `tools/leak-check.py`: private IP and MAC addresses, e-mail addresses, and the
  words listed in the git-ignored `secrets/personal-data.txt` (format — in the `.example` next to
  it). Put your own host names and nicknames there; they must not be written into this repository,
  not even into the check.
- Read the staged diff and the commit message once more against the list above before committing.
- Commit under an identity that is meant to be public — the GitHub noreply address, not a personal
  mailbox.
- Found something that slipped in: fix the files and say so. Rewriting history is the maintainers'
  decision alone.

## How work is done here

- Nothing is installed on the host and no root is used there: the build runs in the container
  built from `docker/Dockerfile` (`make env`).
- The device is never edited by hand. Everything permanent lives in `overlay/` (`make apply`), the
  packages built from source in `build/build-packages.sh` (`make packages`, `make install`), the
  checks in `test/` (`make test`, `make test-input`).
- Every input is pinned in `locks/`, and a rebuild is compared with `manifests/` (`make verify`).
  When a change is intended, refresh them with `make manifests` and show the diff in the pull
  request.
- Run `make lint` before pushing; CI runs the same checks.
