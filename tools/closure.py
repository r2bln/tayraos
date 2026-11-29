#!/usr/bin/env python3
"""Каких пакетов не хватает, чтобы поставить заданные (замыкание зависимостей по базам репозитория
с учётом уже установленного на Pyra). Запускать с python3 -I.

    tools/closure.py [--all] ИМЯ [ИМЯ…]

    state/pkgs-qi.txt  — вывод `LC_ALL=C pacman -Qi` с устройства
    --all              — не считать установленное удовлетворяющим (полное замыкание от пустой системы)
"""
import importlib.util, os, re, sys
W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("repodb", os.path.join(W, "tools", "repodb.py"))
repodb = importlib.util.module_from_spec(spec); spec.loader.exec_module(repodb)


def parse_qi(path):
    inst = {}
    name = None
    for line in open(path, encoding="utf-8", errors="replace").read().split("\n"):
        m = re.match(r"^(\w[\w ]*?)\s*:\s(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).strip()
            if k == "Name":
                name = v
                inst[name] = {"version": "", "provides": []}
            elif name and k == "Version":
                inst[name]["version"] = v
            elif name and k == "Provides" and v != "None":
                inst[name]["provides"] += v.split()
        elif line.startswith("\t") and name and cur == "Provides":
            inst[name]["provides"] += line.split()
        if m:
            cur = m.group(1)
    return inst


def vercmp(a, b):
    """Сравнение версий в духе pacman: epoch:version-release."""
    def split(v):
        epoch = "0"
        if ":" in v:
            epoch, v = v.split(":", 1)
        rel = ""
        if "-" in v:
            v, rel = v.rsplit("-", 1)
        return epoch, v, rel
    def seg_cmp(x, y):
        x = x.replace(":", "."); y = y.replace(":", ".")
        sx = re.split(r"[.\-_+]", x); sy = re.split(r"[.\-_+]", y)
        for i in range(max(len(sx), len(sy))):
            p = sx[i] if i < len(sx) else ""
            q = sy[i] if i < len(sy) else ""
            if p == q:
                continue
            # суффиксы: alpha/beta/pre/rc < release < cp/cvs < p
            low = {"alpha": -3, "beta": -2, "pre": -1, "rc": -1, "": 0, "cvs": 1, "git": 1, "p": 2}
            pm = re.match(r"^([a-z]*)(\d*)([a-z]*)", p); qm = re.match(r"^([a-z]*)(\d*)([a-z]*)", q)
            if pm and qm:
                pa, pn, ps = pm.groups(); qa, qn, qs = qm.groups()
                if pa != qa:
                    return -1 if low.get(pa, 0) < low.get(qa, 0) else 1
                if pn != qn:
                    return -1 if (int(pn) if pn else 0) < (int(qn) if qn else 0) else 1
                if ps != qs:
                    return -1 if low.get(ps, 0) < low.get(qs, 0) else 1
            return -1 if p < q else 1
        return 0
    ea, va, ra = split(a); eb, vb, rb = split(b)
    if ea != eb:
        return -1 if int(ea) < int(eb) else 1
    c = seg_cmp(va, vb)
    return c if c else seg_cmp(ra, rb)


def dep_parts(dep):
    m = re.match(r"^(.+?)([<>=]+)(.+)$", dep)
    return (m.group(1), m.group(2), m.group(3)) if m else (dep, None, None)


def satisfied(dep, inst):
    name, op, ver = dep_parts(dep)
    def ok(pver):
        if op is None:
            return True
        c = vercmp(pver, ver)
        return {"=": c == 0, "<": c < 0, ">": c > 0, "<=": c <= 0, ">=": c >= 0}.get(op, False)
    if name in inst and ok(inst[name]["version"]):
        return True
    for p in inst.values():
        for prov in p["provides"]:
            pn, pop, pver = dep_parts(prov)
            if pn == name:
                # для soname-зависимостей сравниваем с версией из provides
                pv = pver if pop else p["version"]
                if ok(pv):
                    return True
    return False


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    use_inst = "--all" not in sys.argv
    inst = parse_qi(os.path.join(W, "state", "pkgs-qi.txt")) if use_inst else {}
    pkgs = repodb.load()
    need = {}
    why = {}
    queue = [(a, "цель") for a in args]
    while queue:
        name, src = queue.pop(0)
        d = pkgs.get(name)
        if not d:
            print("!! в базах нет пакета %s (нужно для %s)" % (name, src))
            continue
        if d["NAME"][0] in need:
            continue
        need[d["NAME"][0]] = d
        why[d["NAME"][0]] = src
        for dep in d.get("DEPENDS", []):
            dn = dep_parts(dep)[0]
            if dn in need:
                continue
            if use_inst and satisfied(dep, inst):
                continue
            target = dn if dn in pkgs else None
            if target is None:
                # зависимость по soname: ищем, кто её предоставляет
                for p in pkgs.values():
                    if any(dep_parts(x)[0] == dn for x in p.get("PROVIDES", [])):
                        target = p["NAME"][0]
                        break
            if target is None:
                print("!! никто не предоставляет %s (нужно для %s)" % (dep, d["NAME"][0]))
                continue
            queue.append((target, "%s → %s" % (d["NAME"][0], dep)))
    total = sum(int(d.get("CSIZE", ["0"])[0]) for d in need.values())
    for n in sorted(need):
        d = need[n]
        print("%-6s %-36s %-34s %9s байт   ← %s" % (d["repo"], n, d.get("VERSION", [""])[0], d.get("CSIZE", [""])[0], why[n]))
    print("итого %d пакетов, %.1f МБ; по UART (~11 КБ/с) ≈ %.0f мин" % (len(need), total / 1e6, total / 11400 / 60))


if __name__ == "__main__":
    main()
