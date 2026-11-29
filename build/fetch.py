#!/usr/bin/env python3
"""Fetch — or only verify — the pinned inputs of the build. Nothing downloaded is ever executed:
this is GET plus sha256, an OCI registry pulled by digest and `git fetch` checked out at a pinned
commit; every expected digest comes from the lock, never from the network.

    build/fetch.py                        download what is missing or differs, then verify everything
    build/fetch.py --verify               only verify: fail if an input is missing or differs
    build/fetch.py --packages LOCK.tsv    also fetch a locked Arch ARM package set (desktop stage)
    build/fetch.py --force                re-download even when the file is present and correct

Inputs lock: locks/inputs.lock.json. Files land in downloads/ (git-ignored), so a clean checkout
plus `build/fetch.py` reproduces the exact inputs.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOADS = os.path.join(ROOT, "downloads")
LOCK = os.path.join(ROOT, "locks", "inputs.lock.json")
CHUNK = 1 << 20
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


class Fail(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                return h.hexdigest()
            h.update(b)


def git(repo, *args):
    """git в репозитории из downloads/; стандартный вывод последней команды — строка. Каталог
    принадлежит пользователю хоста, а в контейнере скрипт работает от root — без safe.directory
    git откажется его читать."""
    try:
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", repo] + list(args),
                           capture_output=True, text=True)
    except OSError as e:
        raise Fail("git: %s" % e)
    if r.returncode:
        raise Fail("git %s: %s" % (" ".join(args), r.stderr.strip()[-300:]))
    return r.stdout.strip()


def fetch_git(entry, force):
    """Клонировать репозиторий из замка и переключиться на его коммит. Идентификатор коммита сам по себе
    контрольная сумма: он считается по всему дереву и всей истории до него. Клонируется только
    транспорт git — ни хуков, ни настроек репозитория в клон не попадает."""
    # путь берётся из замка; rmtree ниже обязан остаться внутри downloads/
    repo = os.path.join(os.path.realpath(DOWNLOADS), entry["path"])
    if not os.path.realpath(repo).startswith(os.path.realpath(DOWNLOADS) + os.sep):
        raise Fail("path outside downloads/: %s" % entry["path"])
    commit = entry["commit"]
    present = os.path.isdir(os.path.join(repo, ".git"))
    if not force and present and git(repo, "rev-parse", "HEAD") == commit \
            and not git(repo, "status", "--porcelain"):
        return "ok"
    if force or not present:
        print("clone %s" % entry["path"], flush=True)
        shutil.rmtree(repo, ignore_errors=True)
        os.makedirs(repo)
        git(repo, "init", "-q")
        git(repo, "remote", "add", "origin", entry["url"])
    if present:
        print("fetch %s" % entry["path"], flush=True)
    git(repo, "fetch", "-q", "--prune", "origin",
        "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*")
    git(repo, "reset", "-q", "--hard")             # только внутри downloads/: своё рабочее дерево
    git(repo, "clean", "-qfd")
    git(repo, "checkout", "-q", "--detach", commit)
    got = git(repo, "rev-parse", "HEAD")
    if got != commit:
        raise Fail("commit %s, the lock says %s (%s)" % (got, commit, entry["url"]))
    return "fetched"


def verify_git(entry):
    """Рабочее дерево на месте, HEAD — коммит из замка, локальных отличий нет."""
    repo = os.path.join(DOWNLOADS, entry["path"])
    if not os.path.isdir(os.path.join(repo, ".git")):
        raise Fail("missing: %s" % entry["path"])
    got = git(repo, "rev-parse", "HEAD")
    if got != entry["commit"]:
        raise Fail("checked out at %s, the lock says %s: %s" % (got, entry["commit"], entry["path"]))
    if git(repo, "status", "--porcelain"):
        raise Fail("working tree differs from the commit: %s" % entry["path"])


def check(path, digest, size=None):
    """Вернуть True, если файл на месте и совпадает с замком."""
    if not os.path.isfile(path):
        return False
    if size is not None and os.path.getsize(path) != size:
        return False
    return sha256_file(path) == digest


def get(url, dest, headers=None, tries=4):
    """Скачать в dest.part и переименовать. Повторяет при сбоях сети."""
    tmp = dest + ".part"
    for attempt in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(CHUNK)
                    if not b:
                        break
                    f.write(b)
            os.replace(tmp, dest)
            return
        except (urllib.error.URLError, OSError) as e:
            if os.path.exists(tmp):
                os.remove(tmp)
            if attempt == tries:
                raise Fail("%s: %s" % (url, e))
            time.sleep(3 * attempt)


def fetch_file(entry, force):
    path = os.path.join(DOWNLOADS, entry["path"])
    digest = entry["sha256"]
    if not force and check(path, digest, entry.get("size")):
        return "ok"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print("download %s" % entry["path"], flush=True)
    get(entry["url"], path)
    if not check(path, digest, entry.get("size")):
        raise Fail("sha256 mismatch after download: %s (%s)" % (path, entry["url"]))
    return "fetched"


def fetch_oci(img, force):
    """Скачать образ из реестра по дайджестам: индекс → манифест нужной платформы → config и слои."""
    out = os.path.join(DOWNLOADS, img["path"])
    os.makedirs(out, exist_ok=True)
    files = {"config.json": img["config_digest"]}
    files.update({l["file"]: l["digest"] for l in img["layers"]})
    if not force and all(check(os.path.join(out, n), d.split(":")[1]) for n, d in files.items()) \
            and check(os.path.join(out, "manifest.json"), img["manifest_digest"].split(":")[1]):
        return "ok"
    reg, repo = img["registry"], img["repository"]
    tok = json.load(urllib.request.urlopen(
        "https://%s/token?service=%s&scope=repository:%s:pull" % (reg, reg, repo), timeout=60))["token"]
    hdr = {"Authorization": "Bearer " + tok, "Accept": ACCEPT}

    def manifest(ref):
        req = urllib.request.Request("https://%s/v2/%s/manifests/%s" % (reg, repo, ref), headers=hdr)
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
        return raw, json.loads(raw)

    raw, doc = manifest(img["reference"])
    want = img["manifest_digest"]
    got = "sha256:" + hashlib.sha256(raw).hexdigest()
    if doc.get("manifests"):                      # индекс: ищем манифест нужной платформы
        match = [m for m in doc["manifests"] if m.get("platform") == img["platform"]]
        if len(match) != 1 or match[0]["digest"] != want:
            raise Fail("image index of %s:%s does not offer %s with digest %s" % (
                repo, img["reference"], img["platform"], want))
        raw, doc = manifest(want)
    if got != want and "sha256:" + hashlib.sha256(raw).hexdigest() != want:
        raise Fail("manifest digest %s, expected %s" % (got, want))
    open(os.path.join(out, "index.json"), "w").write(json.dumps(json.loads(manifest(img["reference"])[0]), indent=1) + "\n")
    open(os.path.join(out, "manifest.json"), "wb").write(raw)
    if doc["config"]["digest"] != img["config_digest"]:
        raise Fail("config digest %s, expected %s" % (doc["config"]["digest"], img["config_digest"]))
    for name, digest in [("config.json", doc["config"]["digest"])] + [(l["file"], l["digest"]) for l in img["layers"]]:
        dest = os.path.join(out, name)
        if check(dest, digest.split(":")[1]):
            continue
        print("download %s/%s" % (img["path"], name), flush=True)
        get("https://%s/v2/%s/blobs/%s" % (reg, repo, digest), dest, hdr)
        if not check(dest, digest.split(":")[1]):
            raise Fail("blob digest mismatch: %s" % dest)
    with open(os.path.join(out, "SHA256SUMS"), "w") as f:
        for name, digest in sorted(files.items()):
            f.write("%s  %s\n" % (digest.split(":", 1)[1], name))
    return "fetched"


def fetch_packages(lock_path, mirror, force):
    """Пакеты Arch ARM по TSV-замку: репозиторий, имя, версия, файл, sha256."""
    stats = {"ok": 0, "fetched": 0}
    with open(lock_path) as f:
        rows = [l.rstrip("\n").split("\t") for l in f if l.strip() and not l.startswith("#")]
    for repo, name, version, filename, digest in rows[1:]:
        dest = os.path.join(DOWNLOADS, "packages", repo, filename)
        if not force and check(dest, digest):
            stats["ok"] += 1
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        get("%s/%s/%s" % (mirror, repo, filename), dest)
        if not check(dest, digest):
            raise Fail("sha256 mismatch: %s/%s" % (repo, filename))
        stats["fetched"] += 1
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true", help="only verify, download nothing")
    ap.add_argument("--force", action="store_true", help="re-download even when present and correct")
    ap.add_argument("--packages", metavar="LOCK.tsv", help="also fetch this locked package set")
    ap.add_argument("--mirror", default="http://mirror.archlinuxarm.org/armv7h", help="mirror base for --packages")
    a = ap.parse_args()
    lock = json.load(open(LOCK))
    stats = {"ok": 0, "fetched": 0}
    try:
        for e in lock["files"]:
            if a.verify:
                path = os.path.join(DOWNLOADS, e["path"])
                if not check(path, e["sha256"], e.get("size")):
                    raise Fail("missing or differs from the lock: %s" % e["path"])
                stats["ok"] += 1
            else:
                stats[fetch_file(e, a.force)] += 1
        for img in lock["oci_images"]:
            if a.verify:
                out = os.path.join(DOWNLOADS, img["path"])
                need = {"manifest.json": img["manifest_digest"], "config.json": img["config_digest"]}
                need.update({l["file"]: l["digest"] for l in img["layers"]})
                for name, digest in need.items():
                    if not check(os.path.join(out, name), digest.split(":")[1]):
                        raise Fail("missing or differs from the lock: %s/%s" % (img["path"], name))
                stats["ok"] += 1
            else:
                stats[fetch_oci(img, a.force)] += 1
        for e in lock.get("git", []):
            if a.verify:
                verify_git(e)
                stats["ok"] += 1
            else:
                stats[fetch_git(e, a.force)] += 1
        if a.packages:
            if a.verify:
                raise Fail("--verify does not check --packages yet; run without --verify")
            ps = fetch_packages(a.packages, a.mirror, a.force)
            print("packages: %d present, %d fetched" % (ps["ok"], ps["fetched"]))
    except Fail as e:
        print("FAIL: %s" % e, file=sys.stderr)
        return 1
    print("%s: %d input(s) in place, %d fetched" % ("verified" if a.verify else "fetched", stats["ok"], stats["fetched"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
