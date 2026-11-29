#!/usr/bin/env python3
"""Прогон протокола pyra-uart.py на эмуляторе (uart/emu.py): run, put 8 МБ, putmany (дважды — второй
раз всё пропускается), get. Сверяет sha256 и размеры. Регрессионный тест:    make test-uart"""

# (запускать из любого каталога)
import hashlib, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
emu = subprocess.Popen([sys.executable, os.path.join(HERE, "emu.py"), "5555"], stdout=subprocess.DEVNULL)
time.sleep(0.5)
U = [sys.executable, os.path.join(HERE, "pyra-uart.py"), "--port", "socket://127.0.0.1:5555"]
def run(args, t=600):
    r = subprocess.run(U + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=t)
    return r.returncode, r.stdout
def head8():
    p = "/tmp/emu-ft.bin"
    if not os.path.exists(p) or os.path.getsize(p) != 8388608:
        subprocess.run(["head", "-c", "8388608", "/dev/urandom"], stdout=open(p, "wb"), check=True)
    return p
try:
    for f in ("/tmp/emu-put.bin", "/tmp/emu-get.bin"):
        if os.path.exists(f): os.remove(f)
    subprocess.run(["rm", "-rf", "/tmp/emu-cache"], check=True)
    rc, out = run(["run", "echo привет; id -un; pwd"]); print("run: rc=%d %s" % (rc, out.strip().splitlines()[-3:]))
    ft = head8(); want = hashlib.sha256(open(ft, "rb").read()).hexdigest()
    rc, out = run(["--fast", "put", ft, "/tmp/emu-put.bin"]); print("put 8 МБ: rc=%d %s" % (rc, out.strip().splitlines()[-3:]))
    got = hashlib.sha256(open("/tmp/emu-put.bin", "rb").read()).hexdigest() if os.path.exists("/tmp/emu-put.bin") else "-"
    print("put sha256 совпал:", got == want)
    import tempfile
    pkgdir = tempfile.mkdtemp(prefix="emu-pkgs-")
    names = ["pkg-%02d.bin" % i for i in range(14)]
    for n in names:
        with open(os.path.join(pkgdir, n), "wb") as f:
            f.write(os.urandom(20000 + 7000 * hash(n) % 90000))
    open("/tmp/emu-names.txt", "w").write("\n".join(names) + "\n")
    t0 = time.time()
    rc, out = run(["--fast", "putmany", pkgdir, "/tmp/emu-cache", "/tmp/emu-names.txt"])
    print("putmany 14 файлов: rc=%d %.0f с %s" % (rc, time.time() - t0, out.strip().splitlines()[-3:]))
    bad = [n for n in names if os.path.getsize(os.path.join(pkgdir, n)) != os.path.getsize("/tmp/emu-cache/" + n)]
    print("putmany размеры верны:", not bad, bad)
    rc, out = run(["--fast", "putmany", pkgdir, "/tmp/emu-cache", "/tmp/emu-names.txt"])
    print("putmany повтор (пропуски): rc=%d %s" % (rc, out.strip().splitlines()[-2:]))
    import shutil; shutil.rmtree(pkgdir, ignore_errors=True)
    rc, out = run(["--fast", "get", "/tmp/emu-put.bin", "/tmp/emu-get.bin"]); print("get: rc=%d %s" % (rc, out.strip().splitlines()[-2:]))
    got = hashlib.sha256(open("/tmp/emu-get.bin", "rb").read()).hexdigest() if os.path.exists("/tmp/emu-get.bin") else "-"
    print("get sha256 совпал:", got == want)
finally:
    emu.kill()
