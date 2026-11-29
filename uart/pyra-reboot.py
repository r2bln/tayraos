#!/usr/bin/env python3
"""Перезагрузить Pyra командой systemctl reboot и записать загрузку: выход системы (115200) →
U-Boot (1500000) → «Starting kernel» → ядро (115200) → приглашение login.
    pyra-reboot.py [--wait СЕК]     запись — в uart/console/boot-<время>.log"""
import argparse, datetime, os, re, sys, time
import serial
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import importlib.util
spec = importlib.util.spec_from_file_location("pu", os.path.join(HERE, "pyra-uart.py")); pu = importlib.util.module_from_spec(spec); spec.loader.exec_module(pu)

ap = argparse.ArgumentParser(); ap.add_argument("--wait", type=float, default=240); a = ap.parse_args()
stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
out = open(os.path.join(HERE, "console", "boot-%s.log" % stamp), "w", encoding="utf-8")
log = open(os.devnull, "w")
ser, child = pu.open_console(pu.PORT_DEFAULT, log)
t0 = time.time()
def w(s):
    out.write("[%6.1f с] %s" % (time.time() - t0, s.replace("\r\n", "\n").replace("\n", "\n[%6.1f с] " % (time.time() - t0)) if s.strip() else "")); out.flush()
def read_until(baud, patterns, limit):
    ser.baudrate = baud
    buf = ""; start = time.time()
    while time.time() - start < limit:
        n = ser.in_waiting
        if n:
            chunk = ser.read(n).decode("utf-8", "replace")
            w(chunk); buf += chunk
            if any(re.search(p, buf) for p in patterns):
                return True
        else:
            time.sleep(0.05)
    return False
try:
    where = pu.login(child, os.environ.get("PYRA_ROOT_PW", "root"))
    print("-- %s" % where, flush=True)
    child.send("sync ; systemctl reboot\r")
    time.sleep(2)
    ok1 = read_until(pu.BAUD, [r"reboot: Restarting system", r"rebooting"], 60)
    print("-- выход системы: %s (%.0f с)" % ("виден" if ok1 else "НЕ УВИДЕН", time.time() - t0), flush=True)
    time.sleep(1)
    ok2 = read_until(1500000, [r"Starting kernel"], 90)
    print("-- U-Boot → ядро: %s (%.0f с)" % ("виден" if ok2 else "НЕ УВИДЕН", time.time() - t0), flush=True)
    ok3 = read_until(pu.BAUD, [r"login: ?$"], a.wait)
    time.sleep(2); read_until(pu.BAUD, [], 1)
    print("-- приглашение login: %s (%.0f с)" % ("получено" if ok3 else "НЕТ", time.time() - t0), flush=True)
    sys.exit(0 if ok3 else 1)
finally:
    out.close(); ser.close()
