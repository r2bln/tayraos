#!/usr/bin/env python3
"""Прогнать на устройстве проверку набов (test/input/nub-check.py): останавливает службу pyrainput
на время проверки, выполняет скрипт от root через tools/pysh.py и снова запускает службу, если она
работала.    make test-input"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

with open(os.path.join(HERE, "nub-check.py")) as f:
    script = f.read()
cmd = ("cat > /tmp/nub-check.py <<'NUB_CHECK_PY'\n%s\nNUB_CHECK_PY\n"
       "was=$(systemctl is-active pyrainput); systemctl stop pyrainput 2>/dev/null; sleep 1\n"
       "python3 /tmp/nub-check.py; rc=$?\n"
       "rm -f /tmp/nub-check.py\n"
       "[ \"$was\" = active ] && systemctl start pyrainput\n"
       "[ $rc = 0 ]") % script
sys.exit(subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pysh.py"), "root", cmd]).returncode)
