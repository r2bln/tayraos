#!/usr/bin/env python3
"""Установить на работающую Pyra пакеты из out/packages/ (make packages): копирует их по ssh и ставит
от root (pacman -U, все одной транзакцией — зависимости между ними разрешаются).

    tools/install-packages.py            все *.pkg.tar.zst из out/packages (make install)

Пакет той же версии pacman -U --noconfirm пропускает («reinstalling? [y/N]»), поэтому установленные
сначала снимаются: для этих пакетов это и есть переустановка. Конфигурация в /etc не трогается."""
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pyra_config  # noqa: E402

REMOTE = "/tmp/tayraos-packages"


def main():
    pkgs = sorted(glob.glob(os.path.join(ROOT, "out", "packages", "*.pkg.tar.zst")))
    if not pkgs:
        sys.exit("!! в out/packages нет пакетов: сделайте make packages")
    names = []
    for p in pkgs:
        m = re.match(r"(.+)-[^-]+-[^-]+-armv7h\.pkg\.tar\.zst$", os.path.basename(p))
        if not m:
            sys.exit("!! unexpected package name: %s" % os.path.basename(p))
        names.append(m.group(1))
    host = pyra_config.find_host()
    user = pyra_config.get("PYRA_USER", "pyra")
    key = os.path.expanduser(pyra_config.get("PYRA_SSH_KEY", "~/.ssh/id_ed25519"))
    opts = ["-i", key, "-o", "StrictHostKeyChecking=accept-new"]
    target = "%s@%s" % (user, host)
    subprocess.run(["ssh"] + opts + [target, "mkdir -p %s && rm -f %s/*.pkg.tar.zst" % (REMOTE, REMOTE)], check=True)
    subprocess.run(["scp"] + opts + pkgs + ["%s:%s/" % (target, REMOTE)], check=True)
    # короткая команда: pysh.py отправляет её файлом, длинные строки readline портит
    cmd = ("pacman -Q %s >/dev/null 2>&1 && pacman -R --noconfirm %s; "
           "pacman -U --noconfirm %s/*.pkg.tar.zst && rm -rf %s" % (" ".join(names), " ".join(names), REMOTE, REMOTE))
    return subprocess.run([sys.executable, os.path.join(HERE, "pysh.py"), "root", cmd]).returncode


if __name__ == "__main__":
    sys.exit(main())
