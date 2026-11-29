#!/usr/bin/env python3
"""Выполнить команды на Pyra по ssh (Wi-Fi) — вместо кабеля, когда сеть есть.

    tools/pysh.py run 'команда' ['команда'…]    от пользователя pyra (ключ ~/.ssh/id_ed25519_pyra на машине сборки)
    tools/pysh.py root 'команда' ['команда'…]   от root: ssh → su - (пароль root из PYRA_ROOT_PW)

Пароль в командную строку не попадает: вводится в псевдотерминале. Ничего не логирует."""
import os, subprocess, sys
import pexpect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pyra_config  # noqa: E402

HOST = pyra_config.find_host()
KEY = os.path.expanduser(pyra_config.get("PYRA_SSH_KEY", "~/.ssh/id_ed25519"))
USER = pyra_config.get("PYRA_USER", "pyra")
SSH = ["ssh", "-i", KEY, "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "StrictHostKeyChecking=accept-new"]


def main():
    mode, cmds = sys.argv[1], sys.argv[2:]
    if mode == "run":
        for c in cmds:
            print("$ %s" % c, flush=True)
            sys.stdout.flush()
            rc = os.spawnvp(os.P_WAIT, SSH[0], SSH + [USER + "@" + HOST, c])
            print("[rc=%d]\n" % rc, flush=True)
        return 0
    if mode != "root":
        sys.exit("режим: run или root")
    child = pexpect.spawn(SSH[0], SSH[1:] + ["-tt", USER + "@" + HOST], encoding="utf-8", codec_errors="replace", timeout=30)
    child.expect(r"[#$] $")                              # приглашение оболочки пользователя pyra
    child.sendline("su -")
    child.expect("Password:", timeout=20)
    child.sendline(pyra_config.get("PYRA_ROOT_PW", "root"))
    child.expect(r"\[root@[^\]]+\][#$] $", timeout=30)
    child.sendline("export PS1='__PY''RA__# '")
    child.expect_exact("__PYRA__# ", timeout=15)
    bad = 0
    for n, c in enumerate(cmds, 1):
        # Длинные строки в интерактивной оболочке readline искажает (29.11.2026: «date +%s > файл»
        # записало в файл «/bin/bash»). Поэтому каждая команда уходит файлом через scp, а в
        # оболочке выполняется короткий «bash файл».
        path = "/tmp/pysh-%d.sh" % n
        content = "#!/bin/bash\n" + c + "\nrc=$?\nrm -f \"$0\"\necho __RC=$rc\n"
        subprocess.run(["ssh", "-i", KEY, "-o", "StrictHostKeyChecking=accept-new", USER + "@" + HOST,
                        "cat > %s" % path], input=content, text=True, check=True)
        child.sendline("bash %s" % path)
        child.expect_exact("__PYRA__# ", timeout=3600)
        print("$ %s\n%s\n" % (c, child.before.rstrip("\r\n")), flush=True)
        if not child.before.rstrip().endswith("__RC=0"):
            bad += 1
    child.sendline("exit")
    child.sendline("exit")
    child.close(force=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
