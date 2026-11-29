#!/usr/bin/env python3
"""Push the rendered overlay (out/overlay, see tools/render-overlay.py) onto the running Pyra
over ssh, as root, keeping file modes, then reload systemd. For quick iteration: edit overlay/,
`make apply`, look at the device, commit.

    tools/apply-overlay.py            render + push        tools/apply-overlay.py --no-render   push only
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pyra_config  # noqa: E402


def main():
    dest = os.path.join(ROOT, "out", "overlay")
    if "--no-render" not in sys.argv:
        subprocess.run([sys.executable, os.path.join(HERE, "render-overlay.py")], check=True)
    host = pyra_config.find_host()
    user = pyra_config.get("PYRA_USER", "pyra")
    key = os.path.expanduser(pyra_config.get("PYRA_SSH_KEY", "~/.ssh/id_ed25519"))
    opts = ["-i", key, "-o", "StrictHostKeyChecking=accept-new"]
    # В архив — только обычные файлы (без записей каталогов): тогда распаковка в / не трогает права
    # и время модификации самих /etc, /usr и прочих. tar, в отличие от cp -a, проходит через
    # символические ссылки на каталоги (/usr/share/X11/xkb → ../xkb в Arch).
    files = sorted(os.path.relpath(os.path.join(dp, f), dest) for dp, dn, fn in os.walk(dest) for f in fn)
    pack = subprocess.Popen(["tar", "-C", dest, "-czf", "-", "--no-recursion", "-T", "-"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    out, _ = pack.communicate(("\n".join(files) + "\n").encode())
    if pack.returncode:
        sys.exit("!! tar: код %d" % pack.returncode)
    subprocess.run(["ssh"] + opts + ["%s@%s" % (user, host), "cat > /tmp/tayraos-overlay.tgz"], input=out, check=True)
    cmd = ("tar -C / --no-same-owner -xzf /tmp/tayraos-overlay.tgz && rm -f /tmp/tayraos-overlay.tgz "
           "&& systemctl daemon-reload && echo \"APPLIED %d files\"" % len(files))
    r = subprocess.run([sys.executable, os.path.join(HERE, "pysh.py"), "root", cmd])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
