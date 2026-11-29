#!/usr/bin/env python3
"""Render the overlay — the configuration that turns the base image into a configured device —
from overlay/ into out/overlay, substituting the owner's secrets into the templates.

    tools/render-overlay.py            render into out/overlay
    tools/render-overlay.py --check    only check: every placeholder has a value, no secret leaked
                                      into overlay/ itself

Placeholders (only in files named *.tmpl; the suffix is dropped in the output):
    @@NAME@@                value of the variable NAME from the environment or secrets/pyra.env
    @@WIFI_SSID_B64@@       the SSID in base64, as NetworkManager key files spell it
    @@OPT:line with @@X@@@@ the whole line is dropped when X is empty (an optional setting)

Secrets never enter git: secrets/ is ignored, secrets/pyra.env.example documents the variables.
"""
import base64
import os
import re
import shutil
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import pyra_config  # noqa: E402

SRC = os.path.join(ROOT, "overlay")
PRIVATE = ("etc/wpa_supplicant/", "etc/NetworkManager/system-connections/")
PLACEHOLDER = re.compile(r"@@([A-Z0-9_]+(?:_B64)?)@@")


def value(name):
    if name == "WIFI_SSID_B64":
        v = pyra_config.get("WIFI_SSID")
        return base64.b64encode(v.encode()).decode() if v else None
    return pyra_config.get(name)


def render_text(text, rel):
    out = []
    for line in text.splitlines(keepends=True):
        optional = line.startswith("@@OPT:")
        if optional:
            line = line[len("@@OPT:"):]
        def sub(m):
            v = value(m.group(1))
            if not v:
                if optional:
                    return None
                sys.exit("!! %s: нет значения для @@%s@@ (secrets/pyra.env)" % (rel, m.group(1)))
            return v
        pieces = [sub(m) for m in PLACEHOLDER.finditer(line)]
        if any(p is None for p in pieces):
            continue                                   # необязательная строка без значения
        it = iter(pieces)
        out.append(PLACEHOLDER.sub(lambda m: next(it), line))
    return "".join(out)


def main():
    check = "--check" in sys.argv
    dest = os.path.join(ROOT, "out", "overlay")
    if not check:
        shutil.rmtree(dest, ignore_errors=True)
    bad = 0
    for dp, dn, fn in os.walk(SRC):
        for f in sorted(fn):
            src = os.path.join(dp, f)
            rel = os.path.relpath(src, SRC)
            text = open(src, encoding="utf-8").read()
            if not f.endswith(".tmpl") and "@@" in text:
                print("!! %s: есть @@…@@, но файл не .tmpl" % rel)
                bad += 1
            if f.endswith(".tmpl"):
                text = render_text(text, rel)
                rel = rel[:-len(".tmpl")]
            if PLACEHOLDER.search(text) and not f.endswith(".tmpl"):
                print("!! %s: незамещённый шаблон" % rel)
                bad += 1
            if check:
                continue
            dst = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8") as o:
                o.write(text)
            mode = 0o755 if "/sbin/" in "/" + rel or rel.startswith("usr/local/sbin/") else 0o644
            if any(rel.startswith(p) for p in PRIVATE):
                mode = 0o600
            os.chmod(dst, mode)
    # ни одно значение секретов не должно лежать в самом overlay/
    for key in ("WIFI_PSK", "WIFI_SSID"):
        secret = pyra_config.get(key)
        if secret:
            for dp, dn, fn in os.walk(SRC):
                for f in fn:
                    if f.endswith(".md"):                    # документация говорит о переменных, не о значениях
                        continue
                    p = os.path.join(dp, f)
                    if secret in open(p, encoding="utf-8").read():
                        print("!! %s: значение %s лежит в репозитории" % (os.path.relpath(p, ROOT), key))
                        bad += 1
    if bad:
        return 1
    print(("checked" if check else "rendered") + " overlay/" + ("" if check else " → " + os.path.relpath(dest, ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
