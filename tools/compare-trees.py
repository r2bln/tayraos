#!/usr/bin/env python3
"""Compare two file-tree manifests and show what differs — the reproducibility check of a rebuild.

    tools/compare-trees.py OLD/rootfs-tree.txt NEW/rootfs-tree.txt [--ignore REGEX]…

A manifest is what build-rootfs.sh writes (`find . -printf '%y %m %U %G %s %p %l'`, sorted by
path): type, mode, uid, gid, size, path and, for links, the target. The exit status is non-zero
when anything differs that is not covered by --ignore.
"""
import argparse
import re
import sys


def load(path):
    """Манифест двух видов: дерево (find -printf: тип, права, владелец, размер, путь) или
    контрольные суммы (sha256sum). В обоих — словарь «путь → характеристика»."""
    with open(path, encoding="utf-8") as f:
        first = f.readline()
    if re.match(r"^[0-9a-f]{64}  ", first):
        tree = {}
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    h, p = line.rstrip("\n").split("  ", 1)
                    tree[p] = (h,)
        return tree
    tree = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split(" ", 6)
            if len(p) < 6:
                continue
            tree[p[5]] = tuple(p[:5]) + ((p[6],) if len(p) == 7 else ())
    return tree


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--ignore", action="append", default=[], help="path regular expression to ignore")
    ap.add_argument("--quiet-identical", action="store_true", help="print only the summary when nothing differs")
    a = ap.parse_args()
    old, new = load(a.old), load(a.new)
    skip = [re.compile(r) for r in a.ignore]
    hidden = 0
    changes = []
    for path in sorted(set(old) | set(new)):
        if any(r.search(path) for r in skip):
            if old.get(path) != new.get(path):
                hidden += 1
            continue
        if path not in new:
            changes.append(("only in old", path, old[path]))
        elif path not in old:
            changes.append(("only in new", path, new[path]))
        elif old[path] != new[path]:
            changes.append(("changed", path, "%s -> %s" % (" ".join(old[path]), " ".join(new[path]))))
    for kind, path, detail in changes[:200]:
        print("%-11s %-55s %s" % (kind, path, detail if kind == "changed" else " ".join(detail)))
    if len(changes) > 200:
        print("… и ещё %d" % (len(changes) - 200))
    print("%d entries: %d in both and identical, %d differ, %d differing entries ignored by --ignore"
          % (len(set(old) | set(new)), len(set(old) & set(new)) - sum(1 for c in changes if c[0] == "changed"),
             len(changes), hidden))
    return 1 if changes else 0


if __name__ == "__main__":
    sys.exit(main())
