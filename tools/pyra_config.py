"""Local, git-ignored settings shared by the device tools: where the Pyra is and how to reach it.

Reads secrets/pyra.env (KEY=VALUE lines) without overriding variables already set in the
environment, so the same tools work for other people and in CI:

    PYRA_MAC      Wi-Fi MAC of the device — tools find its DHCP address by it (see find_host)
    PYRA_HOST     address, when it is known (skips the lookup by MAC)
    PYRA_USER     ssh user (default pyra)
    PYRA_SSH_KEY  private key for that user (default ~/.ssh/id_ed25519)
    PYRA_ROOT_PW  root password for `su -` on the device (default: the image's root/root)
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.join(ROOT, "secrets", "pyra.env")


def load():
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


def get(key, default=None):
    load()
    v = os.environ.get(key)
    return v if v else default


def find_host():
    """Address of the Pyra: PYRA_HOST, or by its Wi-Fi MAC in the neighbour table (pinging the last
    known address first so that the entry exists there). PYRA_HOST spares the lookup."""
    mac = get("PYRA_MAC")
    host = get("PYRA_HOST")
    if host:
        return host
    cache = os.path.join(ROOT, "secrets", "pyra-last-host")
    if not mac:
        sys.exit("!! задайте PYRA_HOST или PYRA_MAC (secrets/pyra.env, образец — secrets/pyra.env.example)")
    last = open(cache).read().strip() if os.path.exists(cache) else ""
    if last:
        subprocess.run(["ping", "-c", "1", "-W", "2", last], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for line in subprocess.check_output(["ip", "neigh"], text=True).splitlines():
            if mac.lower() in line.lower() and "FAILED" not in line and "INCOMPLETE" not in line:
                found = line.split()[0]
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                with open(cache, "w") as f:
                    f.write(found + "\n")
                return found
    sys.exit("!! Pyra (MAC %s) не найдена в таблице соседей; задайте PYRA_HOST" % mac)
