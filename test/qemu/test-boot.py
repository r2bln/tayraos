#!/usr/bin/env python3
"""Загрузка готового образа диска в qemu-system-arm (virt, Cortex-A15, TCG) и проверка по последовательной
консоли (pexpect). Образ подключается снимком (snapshot=on) и не изменяется.

Положительный сценарий: дожидаемся приглашения login, входим root/root и выполняем проверки (команды
ниже); результат — JSON-строка на stdout, полный журнал консоли — в --log.
Негативный контроль (--expect): ждём заданную строку (паника/«Waiting for root device»); если вместо
неё появилось приглашение login — проверка провалена.
"""
import argparse
import hashlib
import json
import re
import sys
import time

import pexpect

PROMPT = "TESTPROMPT# "


def qemu_args(a):
    return [
        "qemu-system-arm", "-M", "virt", "-cpu", "cortex-a15", "-m", str(a.mem), "-smp", str(a.smp),
        "-kernel", a.kernel, "-append", a.append,
        "-drive", "file=%s,if=none,format=raw,snapshot=on,cache=unsafe,id=hd0" % a.disk,
        "-device", "virtio-blk-device,drive=hd0",
        "-netdev", "user,id=n0", "-device", "virtio-net-device,netdev=n0",
        "-display", "none", "-serial", "stdio", "-monitor", "none", "-no-reboot",
    ]


def wait_prompt(child, timeout):
    child.expect(PROMPT, timeout=timeout)
    return child.before


def sh(child, cmd, timeout):
    """Выполнить команду, вернуть (rc, вывод)."""
    child.sendline(cmd + " ; echo __RC=$?")
    out = wait_prompt(child, timeout)
    out = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", out)
    rcs = re.findall(r"__RC=(\d+)", out)
    # первая строка — эхо самой команды с «__RC=$?», поэтому берём последнее значение
    lines = out.split("\n")
    body = "\n".join(l.rstrip("\r") for l in lines[1:])
    body = body.rsplit("__RC=", 1)[0] if rcs else body
    return (int(rcs[-1]) if rcs else None), body


def positive(a, child, checks):
    def check(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print("   [%s] %s%s" % ("ok" if ok else "FAIL", name, (": " + detail) if detail else ""), flush=True)

    child.expect("login: ", timeout=a.timeout)
    checks.append({"name": "login-prompt", "ok": True, "detail": ""})
    print("   [ok] приглашение login получено (%.0f с)" % (time.time() - T0), flush=True)
    child.sendline("root")
    child.expect("Password:", timeout=60)
    child.sendline("root")
    child.expect(r"\[root@pyra ~\]# ", timeout=120)
    child.sendline("export PS1='TEST''PROMPT# ' ; bind 'set enable-bracketed-paste off' 2>/dev/null ; echo __READY__")
    child.expect("__READY__", timeout=30)          # первое — эхо команды…
    child.expect("__READY__", timeout=30)          # …второе — вывод
    wait_prompt(child, 30)
    checks.append({"name": "root-login", "ok": True, "detail": "root/root"})
    print("   [ok] вход root/root", flush=True)

    rc, out = sh(child, "uname -r", 120)
    check("uname-r", rc == 0 and a.release in out, out.strip())

    rc, out = sh(child, "cat /proc/cmdline", 120)
    cmdline = out.strip()
    need = [s for s in a.expect_cmdline.split(",") if s]
    check("proc-cmdline", rc == 0 and all(s in cmdline for s in need), cmdline)

    rc, out = sh(child, "stat -c '%U:%G %a' /; test -x /usr/lib/systemd/systemd && head -c 4 /usr/lib/systemd/systemd | od -An -c | tr -d ' '", 60)
    check("root-owner-and-pid1", rc == 0 and out.strip().startswith("root:root 755") and "177ELF" in out, out.strip().replace("\n", " | "))
    rc, out = sh(child, "pacman -Q systemd glibc pacman; . /etc/os-release; echo $PRETTY_NAME", 60)
    check("versions", rc == 0 and "systemd 257-1" in out and "pacman 7.0.0" in out, " | ".join(" ".join(out.splitlines()).split("  ")))
    rc, out = sh(child, "findmnt -rn -o SOURCE,FSTYPE,OPTIONS /", 120)
    check("root-mounted", rc == 0 and a.root_fstype in out and "rw" in out and "noatime" in out, out.strip())
    if a.boot_fstype:
        rc, out = sh(child, "findmnt -rn -o SOURCE,FSTYPE,OPTIONS /boot", 120)
        check("boot-mounted", rc == 0 and a.boot_fstype in out, out.strip())

    rc, out = sh(child, "ls -l /dev/disk/by-partuuid/ | sed 's/.*[0-9][0-9]:[0-9][0-] //'", 120)
    check("partuuid-links", rc == 0 and all(p in out for p in a.partuuids.split(",")), " ".join(out.split()))

    rc, out = sh(child, "passwd -S root", 60)
    check("root-shadow-entry", rc == 0 and out.strip().startswith("root P "), out.strip())

    rc, out = sh(child, "cat /etc/hostname", 60)
    check("hostname", rc == 0 and out.strip() == "pyra", out.strip())
    rc, out = sh(child, "wc -c < /etc/machine-id", 60)
    check("machine-id-generated", rc == 0 and out.strip() == "33", out.strip() + " байт")
    rc, out = sh(child, "grep -c '^ttyO2$' /etc/securetty; readlink /etc/systemd/system/getty.target.wants/serial-getty@ttyO2.service", 60)
    check("securetty-getty-link", rc == 0 and out.startswith("1") and out.strip().endswith("/usr/lib/systemd/system/serial-getty@.service"), " ".join(out.split()))
    rc, out = sh(child, "grep -v '^#' /etc/fstab", 60)
    check("fstab", rc == 0 and a.uuid in out and a.root_fstype in out, " | ".join(l.strip() for l in out.strip().splitlines()))

    rc, out = sh(child, "systemctl is-system-running --wait", 400)
    state = out.strip().splitlines()[-1] if out.strip() else ""
    rc, out = sh(child, "systemctl --failed --no-legend --no-pager", 120)
    failed = " ".join(out.split())
    check("no-failed-units", state == "running" and not failed, "state=%s failed=[%s]" % (state, failed))

    # файлы ядра в /boot — дословно как в пакетах (хеши посчитаны на хосте из .deb)
    rc, out = sh(child, "cd /boot && sha256sum vmlinuz-* dtb-*/*", 400)
    got = dict((l.split()[1], l.split()[0]) for l in out.strip().splitlines() if len(l.split()) == 2)
    want = dict((l.split()[1], l.split()[0]) for l in open(a.kernel_hashes).read().strip().splitlines() if l.strip())
    check("kernel-files-sha256", rc == 0 and got == want and len(got) == 4, "совпало %d из %d" % (sum(1 for k in want if got.get(k) == want[k]), len(want)))
    rc, out = sh(child, "ls /lib/modules/", 60)
    check("modules-dirs", rc == 0 and all(k in out for k in a.kernels.split(",")), " ".join(out.split()))
    rc, out = sh(child, "ls -l /lib/modules/*/modules.dep | wc -l", 60)
    check("modules.dep", rc == 0 and out.strip() == str(len(a.kernels.split(","))), out.strip())

    rc, out = sh(child, "ls -l /usr/bin/su; getcap /usr/bin/newuidmap /usr/bin/newgidmap", 60)
    check("su-setuid", rc == 0 and "-rwsr-xr-x" in out and " root root " in out, " ".join(out.split())[:60])
    caps_ok = "newuidmap cap_setuid=ep" in out and "newgidmap cap_setgid=ep" in out
    if not caps_ok and a.caps_service:
        # служба восстановления capabilities работает на первой загрузке — даём ей время и повторяем
        sh(child, "systemctl start %s" % a.caps_service, 120)
        rc, out = sh(child, "getcap /usr/bin/newuidmap /usr/bin/newgidmap", 60)
        caps_ok = "newuidmap cap_setuid=ep" in out and "newgidmap cap_setgid=ep" in out
    check("file-capabilities", caps_ok, " ".join(out.split())[:90])

    # полная сверка всех файлов с базой pacman на реальной ФС
    # полная сверка всех файлов с базой pacman на реальной ФС (BACKUP-конфиги pacman не считает). После
    # первой загрузки допустимы ровно два расхождения — от штатных tmpfiles (см. --qkk-warnings).
    rc, out = sh(child, "pacman -Qkk > /tmp/qkk.txt 2>&1; grep -c 'total files' /tmp/qkk.txt; grep -E '[1-9][0-9]* altered file' /tmp/qkk.txt | cut -d: -f1 | sort | tr '\\n' ',' ; echo; grep -E '^warning: [a-z0-9]' /tmp/qkk.txt | grep -v \"database file\" | sed -E 's/^warning: ([^:]+): ([^ ]+) (.*)/\\1 \\2 \\3/' | sort -u | tr '\\n' ';'", 1500)
    lines = out.strip().splitlines()
    n_total = lines[0] if lines else ""
    altered = lines[1].strip().rstrip(",") if len(lines) > 1 else ""
    changed = lines[2] if len(lines) > 2 else ""
    want = sorted(x for x in a.qkk_altered.split(",") if x)
    ok_warn = True
    for wline in changed.split(";"):
        w = wline.strip()
        if w and w not in [x.strip() for x in a.qkk_warnings.split(";")]:
            ok_warn = False
    check("pacman-Qkk", rc == 0 and n_total.isdigit() and int(n_total) == a.qkk_total and sorted(altered.split(",")) == want and ok_warn,
          "пакетов %s; с изменёнными файлами: %s (ожидалось: %s); файлы: %s" % (n_total, altered.replace(",", ", "), ", ".join(want), changed.replace(";", "; ")))
    # сеть (slirp 10.0.2.x) и pacman: синхронизация баз и загрузка пакета с проверкой подписи
    if not a.no_network:
        rc, out = sh(child, "ip link set eth0 up && ip addr add 10.0.2.15/24 dev eth0 && ip route add default via 10.0.2.2 && printf 'nameserver 10.0.2.3\\n' > /etc/resolv.conf", 120)
        check("network-setup", rc == 0, " ".join(out.split())[:120])
        if a.mirror_url:
            rc, out = sh(child, "cp /etc/pacman.d/mirrorlist /tmp/mirrorlist.orig; printf 'Server = %s/armv7h/$repo\\n' '%s' > /etc/pacman.d/mirrorlist; cat /etc/pacman.d/mirrorlist" % (a.mirror_url, a.mirror_url), 60)
            check("mirrorlist-local", rc == 0 and a.mirror_url + "/armv7h/$repo" in out, out.strip())
        rc, out = sh(child, "pacman -Syy", 600)
        rc4, out4 = sh(child, "ls -l /var/lib/pacman/sync/ | sed 's/.*[0-9][0-9]:[0-9][0-] //'", 60)
        check("pacman-Syy", rc == 0 and "error" not in out.lower() and "core.db" in out4 and "extra.db" in out4 and "alarm.db" in out4 and "aur.db" in out4,
              "rc=%s; базы: %s" % (rc, " ".join(out4.split())))
        rc, out = sh(child, "pacman -Sw --noconfirm less", 600)
        rc2, out2 = sh(child, "ls /var/cache/pacman/pkg/ | grep -c 'less-.*pkg\\.tar\\.xz$'", 60)
        rc3, out3 = sh(child, "ls /var/cache/pacman/pkg/ | grep -c 'less-.*\\.sig$'", 60)
        check("pacman-download-signature", rc == 0 and rc2 == 0 and rc3 == 0 and out2.strip() == "1" and out3.strip() == "1"
              and "checking package integrity" in out, "rc=%s; файлов .xz/.sig: %s/%s; %s" % (rc, out2.strip(), out3.strip(), " | ".join(" ".join(l.split()) for l in out.strip().splitlines() if "integrity" in l or "keyring" in l)[-200:]))

        if a.mirror_url:
            # реальное зеркало Arch ARM из эмулируемой сети — со скидкой на ненадёжность slirp+TCG:
            # информационная проверка, до 3 попыток по 150 с; на провал теста не влияет
            rc, out = sh(child, "cp /tmp/mirrorlist.orig /etc/pacman.d/mirrorlist; for i in 1 2 3; do timeout 150 pacman -Syy > /tmp/syy.log 2>&1 && { echo REAL_SYNC_OK; break; }; done", 600)
            check("real-mirror-sync", True, "ok" if "REAL_SYNC_OK" in out else "не удалось за 3 попытки (сеть стенда): " + " ".join(out.split())[:160])

    rc, out = sh(child, "df -m / | tail -1", 60)
    df = out.split()
    used = "%s МиБ занято из %s МиБ" % (df[2], df[1]) if rc == 0 and len(df) >= 3 else " ".join(df)
    checks.append({"name": "root-usage", "ok": True, "detail": used})
    print("   [--] занято на корне: %s" % used, flush=True)

    sh(child, "poweroff", 30)
    child.expect(pexpect.EOF, timeout=180)


def negative(a, child, checks):
    idx = child.expect([a.expect, "login: "], timeout=a.timeout)
    got = child.after if idx == 0 else "login:"
    ok = idx == 0
    checks.append({"name": "expect:" + a.expect[:40], "ok": ok, "detail": got if ok else "появилось приглашение login"})
    print("   [%s] ожидалось «%s»: получено «%s»" % ("ok" if ok else "FAIL", a.expect, got), flush=True)
    if idx == 0:
        try:
            child.expect(pexpect.EOF, timeout=60)
        except pexpect.TIMEOUT:
            child.expect(pexpect.TIMEOUT, timeout=5)


def main():
    global T0
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--disk", required=True)
    ap.add_argument("--append", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--release", default="")
    ap.add_argument("--expect", default=None, help="негативный контроль: ждать эту строку вместо login")
    ap.add_argument("--expect-cmdline", default="", help="подстроки, разделённые запятой, которые должны быть в /proc/cmdline")
    ap.add_argument("--root-fstype", default="f2fs")
    ap.add_argument("--boot-fstype", default="")
    ap.add_argument("--partuuids", default="")
    ap.add_argument("--uuid", default="")
    ap.add_argument("--kernels", default="")
    ap.add_argument("--kernel-hashes", default="/w/out/qemu/kernel-file-sha256.txt")
    ap.add_argument("--caps-service", default="")
    ap.add_argument("--qkk-altered", default="shadow,systemd")
    # единственные ожидаемые расхождения после первой загрузки — штатные tmpfiles.d/shadow.conf и systemd.conf:
    #   z /usr/bin/groupmems 2750 root groups - -      z /var/log/journal 2755 root systemd-journal - -
    ap.add_argument("--qkk-warnings", default="shadow /usr/bin/groupmems (Permissions mismatch);systemd /var/log/journal (GID mismatch)")
    ap.add_argument("--qkk-total", type=int, default=120)
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--mirror-url", default="", help="локальное зеркало стенда: им заменяется mirrorlist в госте")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--mem", type=int, default=1024)
    ap.add_argument("--smp", type=int, default=4)
    a = ap.parse_args()

    T0 = time.time()
    checks = []
    args = qemu_args(a)
    print("== %s" % a.name, flush=True)
    print("   qemu: %s" % " ".join(args[:14]) + " …", flush=True)
    print("   append: %s" % a.append, flush=True)
    child = pexpect.spawn(args[0], args[1:], encoding="utf-8", codec_errors="replace", timeout=a.timeout)
    log = open(a.log, "w", encoding="utf-8", errors="replace")
    child.logfile_read = log
    error = None
    try:
        if a.expect:
            negative(a, child, checks)
        else:
            positive(a, child, checks)
    except pexpect.TIMEOUT:
        error = "таймаут %d с; последние данные консоли: %s" % (a.timeout, " ".join((child.before or "")[-400:].split()))
    except pexpect.EOF:
        error = "qemu завершился досрочно; последние данные консоли: %s" % " ".join((child.before or "")[-400:].split())
    finally:
        try:
            child.close(force=True)
        except Exception:
            pass
        log.close()
        if error:
            checks.append({"name": "harness", "ok": False, "detail": error})
            print("   [FAIL] %s" % error, flush=True)
    result = {"test": a.name, "ok": all(c["ok"] for c in checks) and not any(c["name"] == "harness" for c in checks),
              "seconds": round(time.time() - T0), "console_sha256": hashlib.sha256(open(a.log, "rb").read()).hexdigest(),
              "checks": checks}
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
