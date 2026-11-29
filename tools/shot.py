#!/usr/bin/env python3
"""Скриншот экрана Pyra → PNG на машине сборки.    tools/shot.py [выход.png]

На устройстве от пользователя сеанса выполняется `xwd -root` (X-сервер LightDM, :0); файл
забирается по scp и преобразуется в PNG здесь. XFCE-программы для этого не годятся: сами GTK-
скриншотеры падают, если декодер изображений не работает."""
import os, struct, subprocess, sys
from PIL import Image

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pyra_config  # noqa: E402

HOST = pyra_config.find_host()
KEY = os.path.expanduser(pyra_config.get("PYRA_SSH_KEY", "~/.ssh/id_ed25519"))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "state", "shot.png")
r = subprocess.run([sys.executable, os.path.join(HERE, "pysh.py"), "root",
                    "runuser -u pyra -- env DISPLAY=:0 XAUTHORITY=/home/pyra/.Xauthority HOME=/home/pyra xwd -root -silent -out /tmp/shot.xwd; chmod 644 /tmp/shot.xwd; ls -la /tmp/shot.xwd 2>/dev/null | tail -1"],
                   stdout=subprocess.PIPE, text=True)
print(r.stdout.strip().splitlines()[-3:] if r.stdout.strip() else "(нет вывода)")
subprocess.run(["scp", "-q", "-o", "StrictHostKeyChecking=accept-new", "-i", KEY, "%s@%s:/tmp/shot.xwd" % (pyra_config.get("PYRA_USER", "pyra"), HOST), "/tmp/pyra-shot.xwd"], check=True)
d = open("/tmp/pyra-shot.xwd", "rb").read()
h = struct.unpack(">25I", d[:100])
hs, w, hgt, bo, bpp, bpl, nc = h[0], h[4], h[5], h[7], h[11], h[12], h[19]     # поля заголовка XWD
# xwd с этого сервера отдаёт 24-битные пиксели по 3 байта (BGR, LSBFirst) и дополняет строку до bpl байт
rowbytes = w * (bpp // 8)
img = Image.new("RGB", (w, hgt))
for y in range(hgt):
    row = d[hs + nc * 12 + y * bpl: hs + nc * 12 + y * bpl + rowbytes]
    img.paste(Image.frombuffer("RGB", (w, 1), row, "raw", "BGR" if bo == 0 else "RGB", rowbytes, 1), (0, y))
img.save(out)
img.resize((w // 2, hgt // 2), Image.LANCZOS).save(out[:-4] + "-small.png")
print("%s: %dx%d, %d байт" % (out, w, hgt, os.path.getsize(out)))
