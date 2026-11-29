#!/usr/bin/env python3
"""Прогнать на устройстве проверку системы ввода (test/input/input-check.py): копирует скрипт по ssh,
останавливает службу pyrainput на время проверки, выполняет скрипт от root через tools/pysh.py и снова
запускает службу, если она работала.    make test-input"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pyra_config  # noqa: E402

REMOTE = "/tmp/input-check.py"


def main():
    host = pyra_config.find_host()
    user = pyra_config.get("PYRA_USER", "pyra")
    key = os.path.expanduser(pyra_config.get("PYRA_SSH_KEY", "~/.ssh/id_ed25519"))
    opts = ["-i", key, "-o", "StrictHostKeyChecking=accept-new"]
    subprocess.run(["scp", "-q"] + opts + [os.path.join(HERE, "input-check.py"), "%s@%s:%s" % (user, host, REMOTE)], check=True)
    # короткая команда: pysh.py отправляет её файлом, длинные строки readline портит
    cmd = ('was=$(systemctl is-active pyrainput); systemctl stop pyrainput 2>/dev/null; sleep 1; '
           'python3 %s; rc=$?; rm -f %s; '
           '[ "$was" = active ] && systemctl start pyrainput; [ $rc = 0 ]' % (REMOTE, REMOTE))
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pysh.py"), "root", cmd]).returncode


if __name__ == "__main__":
    sys.exit(main())
