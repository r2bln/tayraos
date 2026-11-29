#!/usr/bin/env python3
"""Собрать маленький Arch-пакет вручную (без makepkg):    mkpkg.py ВЫХОД.pkg.tar.zst --name ИМЯ --ver ВЕР
    [--desc ТЕКСТ] [--license ЛИЦЕНЦИЯ] [--url АДРЕС] [--depend СПЕК]... [--provides СПЕК]... ФАЙЛ[:ПУТЬ_В_ПАКЕТЕ]...

Формат повторяет то, что выдаёт makepkg (.PKGINFO, .MTREE, файлы). Так сделан openssl3-compat и пакеты
из build/build-packages.sh. Дата пакета — текущая, а при заданном SOURCE_DATE_EPOCH — эта (сборки совпадают байт в байт)."""
import argparse, gzip, hashlib, io, os, subprocess, tarfile, time

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("--name", required=True); ap.add_argument("--ver", required=True)
ap.add_argument("--desc", default=""); ap.add_argument("--license", default="custom:none")
ap.add_argument("--url", default="")
ap.add_argument("--depend", action="append", default=[]); ap.add_argument("--provides", action="append", default=[])
ap.add_argument("files", nargs="+")
a = ap.parse_args()

members = []          # (путь в пакете, данные, mode)
for spec in a.files:
    src, _, dst = spec.partition(":")
    dst = dst or src.lstrip("./")
    st = os.stat(src)
    members.append((dst, open(src, "rb").read(), st.st_mode & 0o777))
size = sum(len(m[1]) for m in members)
now = int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))
info = ["pkgname = %s" % a.name, "pkgbase = %s" % a.name, "pkgver = %s" % a.ver, "pkgdesc = %s" % a.desc,
        "url = %s" % a.url, "builddate = %d" % now, "packager = Pyra Arch <pyra@localhost>", "size = %d" % size,
        "arch = armv7h", "license = %s" % a.license]
info += ["depend = %s" % d for d in a.depend]
info += ["provides = %s" % p for p in a.provides]
allm = [(".PKGINFO", ("\n".join(info) + "\n").encode(), 0o644)] + members
mtree = ["#mtree", "/set type=file uid=0 gid=0 time=%.1f" % now]
dirs = set()
for path, data, mode in allm:
    parts = path.split("/")
    for i in range(1, len(parts)):
        d = "/".join(parts[:i])
        if d not in dirs:
            dirs.add(d)
            mtree.append("/set mode=755 type=dir\n./%s" % d)
    mtree.append("/set mode=%o type=file\n./%s size=%d sha256digest=%s" % (mode, path, len(data), hashlib.sha256(data).hexdigest()))
mtree_txt = "\n".join(mtree) + "\n"
allm.insert(1, (".MTREE", gzip.compress(mtree_txt.encode(), mtime=0), 0o644))

tar = subprocess.Popen(["zstd", "-q", "-f", "-o", a.out], stdin=subprocess.PIPE)
with tarfile.open(fileobj=tar.stdin, mode="w|", format=tarfile.GNU_FORMAT) as t:
    for path, data, mode in allm:
        ti = tarfile.TarInfo(path)
        ti.size = len(data); ti.mode = mode; ti.mtime = now
        t.addfile(ti, io.BytesIO(data))
tar.stdin.close()
rc = tar.wait()
print("%s: %d байт (внутри %s)" % (a.out, os.path.getsize(a.out), ", ".join(p for p, _, _ in allm)))
raise SystemExit(rc)
