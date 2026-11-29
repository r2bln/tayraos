#!/usr/bin/env python3
"""Проверить, что в файлах репозитория нет личных данных — правило из AGENTS.md. Ищет:

- частные и link-local адреса IPv4 (10/8, 172.16/12, 192.168/16, 169.254/16), кроме адресов
  пользовательской сети QEMU (10.0.2.x — там живёт зеркало пакетов для тестов);
- MAC-адреса, кроме примера aa:bb:cc:dd:ee:ff;
- слова из локального списка secrets/personal-data.txt (в git не входит; формат — в .example
  рядом с ним): имена машин, ники, домены. Перечислять их в самом репозитории нельзя — поэтому
  проверка берёт их только из локального файла;
- автор коммитов: если в этом репозитории задан `git config user.email` и это не noreply-адрес
  GitHub — личная почта уйдёт в авторы коммитов публичной истории.

    tools/leak-check.py            все отслеживаемые и новые неигнорируемые файлы
    tools/leak-check.py ФАЙЛ…      только эти файлы

Код выхода ненулевой, если что-то найдено."""
import ipaddress
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELF = os.path.relpath(os.path.abspath(__file__), ROOT)
WORDLIST = os.path.join(ROOT, "secrets", "personal-data.txt")
IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])")
MAC = re.compile(r"(?<![\w:])([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})(?![\w:])")
PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                  "169.254.0.0/16"))
QEMU_NET = ipaddress.ip_network("10.0.2.0/24")


def private_ip(text):
    try:
        a = ipaddress.ip_address(text)
    except ValueError:
        return False
    return a not in QEMU_NET and any(a in n for n in PRIVATE)


def words():
    """Слова из локального списка: (запись, регулярное выражение для поиска)."""
    try:
        lines = open(WORDLIST, encoding="utf-8").read().splitlines()
    except OSError:
        return []
    out = []
    for w in lines:
        w = w.split("#", 1)[0].strip()
        if w:
            out.append((w, re.compile(r"(?<![\w.-])" + re.escape(w) + r"(?![\w.-])", re.I)))
    return out


def files_of(args):
    if args:
        return args
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, check=True).stdout
    return [os.path.join(ROOT, p.decode()) for p in out.split(b"\0") if p]


def git_identity():
    """Адрес, под которым этот репозиторий коммитит, или None, если он не задан."""
    r = subprocess.run(["git", "-C", ROOT, "config", "--get", "user.email"], capture_output=True, text=True)
    return r.stdout.strip() or None


def main():
    hits, words_ = [], words()
    for path in files_of(sys.argv[1:]):
        try:
            if not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > 5_000_000:
                continue
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue                                       # бинарный файл
        rel = os.path.relpath(path, ROOT)
        for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            kind = "IP" if any(private_ip(m) for m in IPV4.findall(line)) else \
                    "MAC" if any(m.lower() != "aa:bb:cc:dd:ee:ff" for m in MAC.findall(line)) else \
                    next((w for w, r in words_ if r.search(line)), None)
            if kind and not (rel == SELF and kind in ("IP", "MAC")):    # в самой проверке диапазоны и записаны
                hits.append("%s:%d: %s" % (rel, n, kind))
    mail = git_identity()
    if mail and not mail.endswith("@users.noreply.github.com"):
        hits.append("git config user.email в этом репозитории — не noreply-адрес GitHub: личная почта "
                    "попадёт в авторы коммитов (git config user.email <аккаунт>@users.noreply.github.com)")
    for h in hits[:60]:
        print("  " + h)
    if hits:
        print("!! личные данные: %d замечаний (AGENTS.md: «No personal data in this repository»)" % len(hits))
    else:
        print("личных данных не найдено (%d слов в локальном списке)" % len(words_))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
