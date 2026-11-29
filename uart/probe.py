#!/usr/bin/env python3
"""Быстрый зонд консоли: на 115200 и 921600 послать Ctrl-Q, Ctrl-C, Enter и посмотреть ответ.
Если оболочка жива — привести линию к 115200 (stty) и напечатать, что было. Ничего не логирует."""
import importlib.util, os, re, sys, time
spec = importlib.util.spec_from_file_location("pu", os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyra-uart.py"))
pu = importlib.util.module_from_spec(spec); spec.loader.exec_module(pu)
port = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB0"
log = open(os.devnull, "w")
ser, child = pu.open_console(port, log)
def rd(t):
    buf = ""; end = time.time() + t
    while time.time() < end:
        try: buf += child.read_nonblocking(size=4096, timeout=1)
        except Exception: pass
    return buf
for baud in (115200, 921600, 460800, 1500000, 230400):
    ser.baudrate = baud
    child.send("\x11\x03"); a = rd(2)
    child.send("\r"); b = rd(2)
    txt = pu.clean(a + b)
    if pu.PROMPT in txt or re.search(r"login: ?$", txt):
        print("на %d консоль жива: %r" % (baud, txt[-120:]))
        if pu.PROMPT in txt:
            child.send("stty 115200 ; echo BACK=$?\r"); time.sleep(0.3); ser.baudrate = 115200
            print("вернул 115200:", repr(pu.clean(rd(3))[-100:]))
        break
    print("на %d: %s" % (baud, "тишина" if not txt.strip() else "мусор (%d байт)" % len(txt)))
ser.close()
