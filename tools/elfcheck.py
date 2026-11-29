#!/usr/bin/env python3
"""Проверить пакет(ы) armv7h до установки: какие версии glibc и других библиотек требуют их ELF-файлы
и какие разделяемые библиотеки им нужны (DT_NEEDED). Ничего не распаковывает на диск и не запускает.
Запускать с python3 -I:    tools/elfcheck.py repo/pkgs/*.pkg.tar.*

Результат сравнить с устройством: glibc 2.39, systemd-libs 257 (LIBSYSTEMD_≤257)."""
import glob, io, lzma, re, struct, subprocess, sys, tarfile


def open_maybe_zst(path):
    f = open(path, "rb")
    if path.endswith(".zst"):
        p = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE)
        return p.stdout
    if path.endswith(".xz"):
        return lzma.open(path)
    return f


def elf_needed(data):
    """DT_NEEDED у ELF32 little-endian."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        return None
    e_phoff, = struct.unpack_from("<I", data, 0x1C)
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x2A)
    loads, dyn = [], None
    for i in range(e_phnum):
        p_type, p_offset, p_vaddr, _, p_filesz = struct.unpack_from("<8I", data, e_phoff + i * e_phentsize)[:5]
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dyn = (p_vaddr, p_filesz)
    if not dyn:
        return []
    def v2o(v):
        for va, off, sz in loads:
            if va <= v < va + sz:
                return off + (v - va)
        return None
    strtab = None; needed = []
    o = v2o(dyn[0])
    for i in range(dyn[1] // 8):
        tag, val = struct.unpack_from("<iI", data, o + i * 8)
        if tag == 0:
            break
        if tag == 1:
            needed.append(val)
        elif tag == 5:
            strtab = val
    if strtab is None:
        return []
    so = v2o(strtab)
    out = []
    for n in needed:
        end = data.index(b"\0", so + n)
        out.append(data[so + n:end].decode())
    return out


def main():
    for path in sum((sorted(glob.glob(a)) for a in sys.argv[1:]), []):
        glibc = (0, 0); libs = {}; needed = set()
        with open_maybe_zst(path) as f, tarfile.open(fileobj=f, mode="r|*") as t:
            for m in t:
                if not m.isfile():
                    continue
                data = t.extractfile(m).read()
                nd = elf_needed(data)
                if nd is None:
                    continue
                needed.update(nd)
                for a, b in set(re.findall(rb"GLIBC_(\d+)\.(\d+)", data)):
                    glibc = max(glibc, (int(a), int(b)))
                for name in set(re.findall(rb"(LIB[A-Z0-9]+_[0-9.]+)", data)):
                    nm = name.decode()
                    key = nm.rsplit("_", 1)[0]
                    v = tuple(int(x) for x in nm.rsplit("_", 1)[1].split("."))
                    if v > libs.get(key, (0,)):
                        libs[key] = v
        print("%s\n    glibc ≤ %d.%d; %s\n    нужны: %s" % (path.rsplit("/", 1)[1], glibc[0], glibc[1],
              " ".join("%s_%s" % (k, ".".join(map(str, v))) for k, v in sorted(libs.items())) or "прочих версий нет",
              " ".join(sorted(needed))))


if __name__ == "__main__":
    main()
