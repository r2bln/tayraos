#!/usr/bin/env python3
"""Мини-pacman для начальной загрузки Pyra без сети: читать базы репозиториев Arch ARM и скачивать
отдельные пакеты с проверкой sha256 (запускать с python3 -I: базы и пакеты — недоверенные данные).

    tools/repodb.py update              скачать базы core/extra/alarm/aur (armv7h) в repo/db/
    tools/repodb.py show ИМЯ [ИМЯ…]     карточка пакета: версия, файл, размер, зависимости
    tools/repodb.py fetch ИМЯ [ИМЯ…]    скачать пакет (+ .sig) в repo/pkgs/, сверить sha256
    tools/repodb.py search СЛОВО        имена пакетов, содержащие слово
"""
import hashlib, os, sys, tarfile, urllib.parse, urllib.request

W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBDIR = os.path.join(W, "repo", "db")
PKGDIR = os.path.join(W, "repo", "pkgs")
MIRROR = "http://mirror.archlinuxarm.org/armv7h"
REPOS = ["core", "extra", "alarm", "aur"]


def fetch(url, dest, timeout=600):
    tmp = dest + ".part"
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    os.replace(tmp, dest)


def load():
    pkgs = {}
    for repo in REPOS:
        path = os.path.join(DBDIR, repo, "%s.db" % repo)
        if not os.path.exists(path):
            continue
        with tarfile.open(path, "r:*") as t:
            entries = {}
            for m in t:
                if not (m.name.endswith("/desc") or m.name.endswith("/depends")):
                    continue
                d = entries.setdefault(m.name.rsplit("/", 1)[0], {})
                field = None
                for line in t.extractfile(m).read().decode("utf-8", "replace").split("\n"):
                    if line.startswith("%") and line.endswith("%"):
                        field = line[1:-1]
                        d[field] = []
                    elif line.strip():
                        d[field].append(line.strip())
            for d in entries.values():
                d["repo"] = repo
                name = d.get("NAME", ["?"])[0]
                pkgs.setdefault(name, d)
    return pkgs


def main():
    cmd = sys.argv[1]
    if cmd == "update":
        for repo in REPOS:
            os.makedirs(os.path.join(DBDIR, repo), exist_ok=True)
            url = "%s/%s/%s.db" % (MIRROR, repo, repo)
            fetch(url, os.path.join(DBDIR, repo, "%s.db" % repo))
            print("%-6s %8d байт" % (repo, os.path.getsize(os.path.join(DBDIR, repo, "%s.db" % repo))))
        return
    pkgs = load()
    if cmd == "search":
        for n in sorted(pkgs):
            if sys.argv[2].lower() in n.lower():
                d = pkgs[n]
                print("%-6s %-34s %s" % (d["repo"], n, d.get("VERSION", [""])[0]))
        return
    for name in sys.argv[2:]:
        d = pkgs.get(name)
        if not d:
            print("!! нет пакета %s" % name)
            continue
        if cmd == "show":
            for k in ("repo", "VERSION", "FILENAME", "ARCH", "CSIZE", "ISIZE", "DEPENDS", "MAKEDEPENDS", "CONFLICTS", "PROVIDES", "REPLACES"):
                if k in d:
                    print("%-14s %s" % (k if k != "repo" else "REPO", "  ".join(d[k]) if isinstance(d[k], list) else d[k]))
        elif cmd == "fetch":
            url = "%s/%s/%s" % (MIRROR, d["repo"], urllib.parse.quote(d["FILENAME"][0]))
            dest = os.path.join(PKGDIR, d["FILENAME"][0])
            ok = False
            if os.path.exists(dest):
                h = hashlib.sha256(open(dest, "rb").read()).hexdigest()
                ok = (h == d.get("SHA256SUM", [""])[0])
            if not ok:
                fetch(url, dest)
                h = hashlib.sha256(open(dest, "rb").read()).hexdigest()
                ok = (h == d.get("SHA256SUM", [""])[0])
            print("%-55s %9d байт  sha256 %s" % (d["FILENAME"][0], os.path.getsize(dest), "ок" if ok else "НЕ СОВПАЛ"))
            if not ok:
                sys.exit(2)


if __name__ == "__main__":
    main()
