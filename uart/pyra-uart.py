#!/usr/bin/env python3
"""Консоль Pyra через UART: мост FT232R на Pyra → /dev/ttyUSB0 на машине сборки, 115200 8N1.

    pyra-uart.py peek [-t СЕК]              послать Enter и показать, что отвечает консоль
    pyra-uart.py run 'команда' ['команда'…] войти root и выполнить команды; вывод — на stdout
    pyra-uart.py put ЛОКАЛЬНЫЙ УДАЛЁННЫЙ     передать файл на Pyra (base64 по кускам; 115200 → ~11 КБ/с)
    pyra-uart.py --fast putmany КАТАЛОГ УДАЛЁННЫЙ_КАТАЛОГ СПИСОК   много файлов одним сеансом
    pyra-uart.py get УДАЛЁННЫЙ ЛОКАЛЬНЫЙ     забрать файл с Pyra
    --fast [--baud N]                       после входа поднять скорость линии (по умолчанию 3 Мбауд,
                                            ~150 КБ/с) и вернуть 115200 перед выходом

Каждый запуск: открыть порт → войти (пароль root из PYRA_ROOT_PW, по умолчанию root) → выполнить
запрошенное → выйти (root-оболочка на консоли не остаётся) → закрыть порт.
Всё, что прошло по линии в обе стороны, пишется в uart/console-ГГГГММДД.log.

Правила линии (выработаны 29.11.2026, см. put_file):
  • в сеансе нет программного управления потоком (stty -ixoff -ixon с обеих сторон);
  • данные на устройство идут только в «сыром» режиме tty и только после маркера готовности;
  • порция данных всегда меньше буферов tty устройства (64 + 4 КБ).
"""
import argparse
import base64
import datetime
import os
import re
import select
import sys
import time

import pexpect.fdpexpect
import serial

HERE = os.path.dirname(os.path.abspath(__file__))
PORT_DEFAULT = "/dev/ttyUSB0"
BAUD = 115200
FAST_BAUD = 3000000        # FT232R и UART OMAP держат 3 Мбауд; getty после выхода возвращает 115200
PROMPT = "__PYRA__# "
STTY_SESSION = "stty -echo -ixoff -ixon"      # эхо off (вывод не дублируется), без ^S/^Q в обе стороны


def open_console(port, log):
    if "://" in port:                            # эмулятор uart/emu.py: socket://127.0.0.1:5555
        ser = serial.serial_for_url(port, timeout=None, write_timeout=10)
    else:
        ser = serial.Serial(port=None, baudrate=BAUD, bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                            stopbits=serial.STOPBITS_ONE, timeout=None, write_timeout=10,
                            rtscts=False, dsrdtr=False, xonxoff=False)
        ser.port = port
        ser.open()                               # порт в «сыром» режиме: всё делает сторона Pyra
    child = pexpect.fdpexpect.fdspawn(ser.fileno(), encoding="utf-8", codec_errors="replace", timeout=20)
    child.logfile = log
    return ser, child


def clean(text):
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07?", "", text)
    return text.replace("\r", "")


def login(child, password):
    """Войти как root. Возвращает описание того, что застали на консоли."""
    child.send("\r")
    i = child.expect([re.escape(PROMPT), r"login: $", r"\[root@[^\]]+\][#$] $"], timeout=15)
    if i == 0:
        # осталась от прерванного запуска; настройки tty могли остаться любыми — приводим
        child.send(STTY_SESSION + " ; echo __RC=$?\r")
        child.expect_exact(PROMPT, timeout=15)
        return "на консоли уже была оболочка root с нашей подсказкой"
    if i == 2:
        where = "на консоли уже была оболочка root"
    else:
        where = "приглашение login"
        child.send("root\r")
        child.expect("Password:", timeout=15)
        child.send(password + "\r")
        j = child.expect([r"\[root@[^\]]+\][#$] $", "Login incorrect"], timeout=30)
        if j == 1:
            raise SystemExit("!! пароль root не принят (PYRA_ROOT_PW)")
    # уникальная подсказка, которой нет в эхе команды; эхо выключаем, чтобы вывод не дублировался
    child.send(STTY_SESSION + " ; export PS1='__PY''RA__# '\r")
    child.expect_exact(PROMPT, timeout=15)                     # единственная подсказка — уже новая
    return where


def run_commands(child, commands, out, timeout=60):
    for n, cmd in enumerate(commands, 1):
        child.send(cmd + " ; echo __RC=$?\r")
        child.expect_exact(PROMPT, timeout=timeout)
        text = clean(child.before)
        m = re.search(r"__RC=(\d+)\s*$", text)
        rc = m.group(1) if m else "?"
        body = text[:m.start()].rstrip("\n") if m else text
        out.write("$ %s\n%s\n[rc=%s]\n\n" % (cmd, body, rc))
        out.flush()


def logout(child):
    try:
        child.send("stty echo ; exit\r")
        child.expect([r"login: $", re.escape(PROMPT)], timeout=15)
        if "__PYRA__# " in child.after:
            child.send("exit\r")                                 # например, вложенная оболочка
            child.expect(r"login: $", timeout=15)
        return True
    except pexpect.TIMEOUT:
        return False


def switch_baud(ser, child, baud):
    """Переключить скорость обеих сторон. Устройство меняет её командой stty и секунду молчит,
    чтобы успел переключиться наш конец; приглашение ждём уже на новой скорости."""
    if ser.baudrate == baud:
        return
    child.send("stty %d ; sleep 1 ; echo __RC=$?\r" % baud)
    time.sleep(0.4)
    ser.baudrate = baud
    child.expect_exact(PROMPT, timeout=15)
    m = re.search(r"__RC=(\d+)\s*$", clean(child.before))
    if not m or m.group(1) != "0":
        ser.baudrate = BAUD
        raise SystemExit("!! не удалось переключить порт на %d бод" % baud)


def send_bytes(ser, data, pause=0.0):
    """Записать байты в порт до конца. Порт открыт неблокирующим: при заполнении буфера os.write
    отвечает EAGAIN, а запись может быть короткой — и то и другое надо повторять (29.11.2026:
    именно необработанный EAGAIN/короткая запись, а не устройство, испортили первую передачу)."""
    fd = ser.fileno()
    pos = 0
    while pos < len(data):
        try:
            pos += os.write(fd, data[pos:pos + 16384])
        except BlockingIOError:
            select.select([], [fd], [], 10)
        if pause:
            time.sleep(pause)


def wait_marker(ser, child, first_timeout):
    """Дождаться маркера «D <код> <размер>» и вернуть match с группами (None — устройство молчит).
    Если head ждёт недостающие байты (в raw-режиме сигналов нет), досылать заполнитель малыми
    порциями, пока маркер не придёт."""
    for i in range(20):                       # 20 × 4 КБ = 80 КБ — больше любого куска; дальше бессмысленно
        try:
            j = child.expect([r"\r?\nD (\d+) (\d+)\r?\n", pexpect.TIMEOUT], timeout=first_timeout if i == 0 else 1)
            if j == 0:
                return child.match                 # группы: код возврата, размер TMP
        except pexpect.TIMEOUT:
            pass
        if i == 0:
            print("   кусок не завершён — досылаю заполнитель", flush=True)
        send_bytes(ser, b"\n" * 4096)
    return None


def put_file(ser, child, local, remote, chunk=32768, line=1024, verbose=True, dosync=True):
    """Передать файл на Pyra по кускам с проверкой каждого.

    Кусок ≤ chunk байт кодируется в base64 отдельно (строки по `line` символов) и читается командой
        S=$(stty -g) ; stty raw -echo -ixoff -ixon ; printf '\\nR\\n' ; head -c N | base64 -d >> TMP ;
        sttty_rc=$? ; stty "$S" -ixoff -ixon ; printf "\nD $sttty_rc $(stat -c %s TMP)\n"
    (N — длина текста куска). Данные отправляются только после маркера R — когда tty уже в raw-режиме
    и никакого stty больше не выполняется. Маркер D несёт код возврата и размер TMP — по нему кусок
    и проверяется; при расхождении TMP обрезается до прежнего размера и кусок повторяется.

    Почему так (29.11.2026):
    • в каноническом режиме ядро теряет байты уже на 460800 («ttyO2: input overrun(s)»);
      в raw 921600…3 Мбауд идут без искажений;
    • текст куска < 64 КБ — меньше буферов tty: переполнение исключено, даже если читатель застрянет;
    • поток, ушедший до переключения приёмника (02:46), переполнил буферы, драйвер omap-serial
      выключил прерывания приёма (throttle), и консоль замолчала до выключения кнопкой.
    Файл собирается в tmpfs (/tmp) и в конце копируется на место; сверку sha256 делает вызывающий."""
    data = open(local, "rb").read()
    tmp = "/tmp/.pyra-put-%d" % os.getpid()
    child.send("rm -f %s ; echo __RC=$?\r" % tmp)
    child.expect_exact(PROMPT, timeout=30)
    t0 = time.time()
    ok = True
    sent = 0
    retries = 0
    for off in range(0, len(data), chunk):
        part = data[off:off + chunk]
        b64 = base64.b64encode(part).decode("ascii")
        text = ("\n".join(b64[i:i + line] for i in range(0, len(b64), line)) + "\n").encode("ascii")
        assert len(text) < 60000
        lines = [text[i:i + line + 1] for i in range(0, len(text), line + 1)]
        for attempt in range(4):
            child.send("S=$(stty -g) ; stty raw -echo -ixoff -ixon ; printf '\\nR\\n' ; head -c %d | base64 -d >> %s ; "
                       "sttty_rc=$? ; stty \"$S\" -ixoff -ixon ; printf \"\\nD $sttty_rc $(stat -c %%s %s)\\n\"\r"
                       % (len(text), tmp, tmp))
            try:
                child.expect([r"\r?\nR\r?\n", pexpect.TIMEOUT], timeout=15)
            except pexpect.TIMEOUT:
                print("!! устройство не подтвердило готовность к приёму (смещение %d)" % off)
                return False
            for l in lines:
                send_bytes(ser, l)
            m = wait_marker(ser, child, 20 + len(text) // 3000)
            if m is None:
                print("!! устройство не отвечает (смещение %d)" % off)
                return False
            child.expect_exact(PROMPT, timeout=30)
            if m.group(1) == "0" and int(m.group(2)) == off + len(part):
                break
            retries += 1
            if verbose:
                print("   кусок на смещении %d пришёл неверно (код %s, размер %s, ждём %s), повтор %d" % (
                    off, m.group(1), m.group(2), off + len(part), retries))
            child.send("truncate -s %d %s ; echo __RC=$?\r" % (off, tmp))
            child.expect_exact(PROMPT, timeout=30)
        else:
            print("!! кусок на смещении %d не удался после 4 попыток" % off)
            ok = False
            break
        sent = off + len(part)
    if ok:
        child.send(("cp %s %s && sync" if dosync else "cp %s %s") % (tmp, remote) + " ; echo __RC=$?\r")
        child.expect_exact(PROMPT, timeout=120)
        m = re.search(r"__RC=(\d+)\s*$", clean(child.before))
        ok = bool(m) and m.group(1) == "0"
    child.send("rm -f %s ; echo __RC=$?\r" % tmp)
    child.expect_exact(PROMPT, timeout=30)
    dt = time.time() - t0
    print("-- передано %s → %s: %d байт за %.0f с (%.0f КБ/с)%s%s" % (
        local, remote, sent, dt, sent / max(dt, 0.001) / 1024,
        "" if not retries else ", повторов кусков: %d" % retries,
        "" if ok else "  !! НЕ ПОЛНОСТЬЮ" if sent < len(data) else "  !! копирование не удалось"), flush=True)
    return ok


def put_many(ser, child, localdir, remotedir, names, log):
    """Передать много файлов в каталог на Pyra в одном сеансе (одно включение --fast).
    Файлы, уже лежащие там с тем же размером, пропускаются — после сбоя передачу можно продолжить.
    Каждый файл собирается в tmpfs и копируется в каталог; sync — один в конце."""
    child.send("mkdir -p %s ; cd %s && for f in *; do [ -f \"$f\" ] && stat -c \"%%s $f\" \"$f\"; done ; echo __RC=$?\r"
               % (remotedir, remotedir))
    child.expect_exact(PROMPT, timeout=60)
    have = {}
    for line in clean(child.before).split("\n"):
        m = re.match(r"^(\d+) (.+)$", line.strip())
        if m:
            have[m.group(2)] = int(m.group(1))
    t0 = time.time()
    ok = skipped = failed = 0
    nbytes = 0
    for n, name in enumerate(names, 1):
        local = os.path.join(localdir, name)
        size = os.path.getsize(local)
        if have.get(name) == size:
            skipped += 1
            continue
        try:
            if put_file(ser, child, local, remotedir.rstrip("/") + "/" + name, verbose=False, dosync=False):
                ok += 1
                nbytes += size
            else:
                failed += 1
                print("!! не передан: %s" % name, flush=True)
        except (pexpect.TIMEOUT, pexpect.EOF) as e:
            failed += 1
            print("!! сеанс прервался на %s: %r" % (name, e), flush=True)
            log.write("FAIL %s %r\n" % (name, e)); log.flush()
            return ok, skipped, failed, nbytes, False
        if n % 20 == 0 or n == len(names):
            dt = time.time() - t0
            print("   %d/%d: передано %d, пропущено %d, сбой %d; %.1f МБ за %.0f с (%.0f КБ/с)" % (
                n, len(names), ok, skipped, failed, nbytes / 1e6, dt, nbytes / max(dt, 1) / 1024), flush=True)
        log.write("%s %d\n" % (name, size)); log.flush()
    child.send("sync ; echo __RC=$?\r")
    child.expect_exact(PROMPT, timeout=300)
    return ok, skipped, failed, nbytes, True


def get_file(child, remote, local):
    """Забрать файл с Pyra (base64) и записать в local."""
    child.send("base64 %s ; echo __RC=$?\r" % remote)
    child.expect_exact(PROMPT, timeout=300)
    text = re.sub(r"\s+", "", clean(child.before))             # base64 без переводов строк; ANSI-коды убраны
    m = re.search(r"__RC=(\d+)$", text)
    if not m or m.group(1) != "0":
        print("-- не получилось забрать %s: %r" % (remote, clean(child.before)[-200:]))
        return False
    data = base64.b64decode(text[:m.start()].split("__RC=")[0])
    open(local, "wb").write(data)
    print("-- забрано %s → %s: %d байт" % (remote, local, len(data)))
    return True


def drain(child, seconds, log, stop_patterns=(), quiet_after=None):
    """Читать линию до `seconds` секунд; вернуть (текст, время последних данных)."""
    text = ""
    start = last = time.time()
    while time.time() - start < seconds:
        try:
            chunk = child.read_nonblocking(size=8192, timeout=1)
        except pexpect.TIMEOUT:
            chunk = ""
        if chunk:
            text += chunk
            last = time.time()
            log.write(chunk)
            log.flush()
            if any(re.search(p, text) for p in stop_patterns):
                break
        if quiet_after is not None and text and time.time() - last > quiet_after:
            break
    return text, last


def action_poweroff(port, log):
    ser, child = open_console(port, log)
    where = login(child, os.environ.get("PYRA_ROOT_PW", "root"))
    print("-- %s" % where)
    child.send("sync; sync; systemctl poweroff\r")
    text, last = drain(child, 150, log, stop_patterns=[r"reboot: Power down", r"reboot: System halted"],
                       quiet_after=25)
    tail = clean(text).strip()
    print("-- последние строки консоли:")
    print("\n".join(l for l in tail.splitlines()[-14:] if l.strip()))
    ser.close()
    if re.search(r"reboot: Power down|reboot: System halted", text):
        print("ВЕРДИКТ: устройство выключилось")
        return 0
    if "A stop job is running" in tail[-600:]:
        print("ВЕРДИКТ: выключение остановилось на stop job — зависло; выключите удержанием кнопки питания (~8 с)")
        return 2
    print("ВЕРДИКТ: устройство не выключилось за отведённое время — выключите удержанием кнопки питания (~8 с)")
    return 2


def action_record(port, wait_s, out_path, log):
    """Запись загрузки: U-Boot на 1500000 → ядро на 115200 → приглашение login."""
    out = open(out_path, "w", encoding="utf-8")
    ser = serial.Serial(port=None, baudrate=1500000, timeout=1, write_timeout=5)
    ser.port = port
    ser.open()
    t0 = time.time()
    phase = "U-Boot, 1500000"
    buf = ""
    got = False
    while time.time() - t0 < wait_s:
        chunk = ser.read(8192).decode("utf-8", "replace")
        if not chunk:
            time.sleep(0.2)
            continue
        if not got:
            got = True
            print("первые данные через %.0f с после старта записи (фаза: %s)" % (time.time() - t0, phase), flush=True)
        stamp = "[%7.1f с] " % (time.time() - t0)
        out.write(stamp + chunk.replace("\r\n", "\n").replace("\n", "\n" + stamp))
        out.flush()
        buf += chunk
        if phase.startswith("U-Boot") and "Starting kernel" in buf:
            phase = "ядро, 115200"
            print("U-Boot передал управление ядру: %.1f с; переключаюсь на 115200" % (time.time() - t0), flush=True)
            ser.baudrate = 115200
            buf = ""
        elif phase.startswith("ядро") and re.search(r"login: ?\s*$", buf[-300:]):
            time.sleep(4)
            chunk = ser.read(65536).decode("utf-8", "replace")
            if chunk:
                out.write(chunk)
            print("приглашение login через %.1f с после начала записи" % (time.time() - t0), flush=True)
            break
    ser.close()
    out.close()
    if not got:
        print("за %.0f с устройство не начало выдавать данные" % wait_s)
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["peek", "run", "poweroff", "record", "put", "get", "putmany"])
    ap.add_argument("commands", nargs="*", help="команды для run")
    ap.add_argument("--port", default=PORT_DEFAULT)
    ap.add_argument("-t", "--seconds", type=float, default=6, help="сколько слушать в peek")
    ap.add_argument("--wait", type=float, default=1800, help="record: сколько ждать включения устройства, с")
    ap.add_argument("--out", default="", help="record: файл записи загрузки")
    ap.add_argument("--timeout", type=float, default=60, help="run: предел времени на одну команду, с")
    ap.add_argument("--fast", action="store_true",
                    help="поднять скорость линии после входа (см. --baud) и вернуть 115200 перед выходом")
    ap.add_argument("--baud", type=int, default=FAST_BAUD, help="скорость для --fast, бод (по умолчанию %d)" % FAST_BAUD)
    a = ap.parse_args()

    os.makedirs(os.path.join(HERE, "console"), exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = open(os.path.join(HERE, "console", "console-%s.log" % stamp), "a", encoding="utf-8")
    log.write("\n===== %s: %s =====\n" % (datetime.datetime.now().isoformat(timespec="seconds"), a.action))
    if a.action in ("poweroff", "record"):              # эти режимы сами открывают порт
        try:
            if a.action == "poweroff":
                sys.exit(action_poweroff(a.port, log))
            out = a.out or os.path.join(HERE, "console", "boot-%s.log" % stamp)
            print("запись загрузки → %s" % out, flush=True)
            sys.exit(action_record(a.port, a.wait, out, log))
        finally:
            log.write("===== конец %s =====\n" % datetime.datetime.now().isoformat(timespec="seconds"))
            log.close()
    ser, child = open_console(a.port, log)
    try:
        if a.action == "peek":
            child.send("\r")
            end = datetime.datetime.now().timestamp() + a.seconds
            buf = ""
            while datetime.datetime.now().timestamp() < end:
                try:
                    buf += child.read_nonblocking(size=4096, timeout=1)
                except pexpect.TIMEOUT:
                    pass
                except pexpect.EOF:
                    break
            print(clean(buf))
        else:
            if not a.commands:
                sys.exit("для run нужны команды")
            where = login(child, os.environ.get("PYRA_ROOT_PW", "root"))
            print("-- %s" % where)
            switch_baud(ser, child, a.baud if a.fast else BAUD)
            if a.action == "putmany":
                if len(a.commands) != 3:
                    sys.exit("putmany: нужны локальный каталог, удалённый каталог и файл со списком имён")
                localdir, remotedir, listfile = a.commands
                names = [l.strip() for l in open(listfile) if l.strip()]
                mlog = open(os.path.join(HERE, "putmany.log"), "a")
                mlog.write("\n===== %s: %d файлов → %s\n" % (
                    datetime.datetime.now().isoformat(timespec="seconds"), len(names), remotedir))
                done, skipped, failed, nbytes, alive = put_many(ser, child, localdir, remotedir, names, mlog)
                print("-- передано %d, пропущено %d (уже были), сбой %d; %.1f МБ за сеанс%s" % (
                    done, skipped, failed, nbytes / 1e6, "" if alive else "; !! сеанс прервался"), flush=True)
                mlog.write("ИТОГ ok=%d skipped=%d failed=%d bytes=%d\n" % (done, skipped, failed, nbytes)); mlog.close()
                if failed or not alive:
                    sys.exit(3)
                ok = True
            elif a.action == "put":
                if len(a.commands) != 2:
                    sys.exit("put: нужны локальный и удалённый путь")
                ok = put_file(ser, child, *a.commands)
            elif a.action == "get":
                if len(a.commands) != 2:
                    sys.exit("get: нужны удалённый и локальный путь")
                ok = get_file(child, *a.commands)
            else:
                run_commands(child, a.commands, sys.stdout, a.timeout)
                ok = True
            if not ok:
                sys.exit(1)
            switch_baud(ser, child, BAUD)
            print("-- выход из оболочки %s" % ("выполнен" if logout(child) else "НЕ подтверждён"))
    except pexpect.TIMEOUT:
        tail = clean(child.before or "")[-400:]
        if a.fast:
            ser.baudrate = BAUD
        logout(child)                                            # не оставляем оболочку root на консоли
        sys.exit("!! таймаут; последнее с консоли: %r" % tail)
    finally:
        ser.close()
        log.write("===== конец %s =====\n" % datetime.datetime.now().isoformat(timespec="seconds"))
        log.close()


if __name__ == "__main__":
    main()
