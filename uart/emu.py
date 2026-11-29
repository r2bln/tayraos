#!/usr/bin/env python3
"""Эмулятор консоли Pyra на машине сборки — для проверки протокола pyra-uart.py без устройства.

    emu.py [ПОРТ]     поднимает мост TCP→pty (по умолчанию 127.0.0.1:5555) и печатает адрес

pyra-uart.py подключается так:   --port socket://127.0.0.1:5555
На подчинённой стороне pty крутится цикл «getty → login (root/любой пароль) → bash» с приглашением
[root@emu ~]# — как на устройстве. Скорость и буферы тут не те, что у UART: проверяется только логика
рукопожатий, а не поведение линии."""
import fcntl, os, pty, select, socket, subprocess, sys, termios, threading, time

portno = int(sys.argv[1]) if len(sys.argv) > 1 else 5555
master, slave = pty.openpty()

def readline():
    buf = b""
    while not buf.endswith(b"\n"):
        buf += os.read(slave, 1)
    return buf.replace(b"\r", b"").replace(b"\n", b"").decode()

def echo(on):
    attrs = termios.tcgetattr(slave)
    attrs[3] = (attrs[3] | termios.ECHO) if on else (attrs[3] & ~termios.ECHO)
    termios.tcsetattr(slave, termios.TCSANOW, attrs)

def device():
    """«Устройство»: getty → login → bash, снова и снова. Пустой ответ на login — снова приглашение
    (как у настоящего agetty); пароль без эха."""
    os.makedirs("/tmp/emu-home", exist_ok=True)
    env = dict(os.environ, PS1="[root@emu ~]# ", TERM="linux", HOME="/tmp/emu-home")
    first = True
    while True:
        echo(True)
        os.write(slave, (b"\r\nArch Linux ARM emu (ttyEMU)\r\n\r\n" if first else b"\r\n") + b"emu login: ")
        first = False
        user = readline()
        if not user:
            continue
        echo(False)
        os.write(slave, b"Password: ")
        readline()
        os.write(slave, b"\r\n")
        echo(True)
        p = subprocess.Popen(["bash", "--norc", "--noprofile", "-i"], stdin=slave, stdout=slave, stderr=slave,
                             env=env, cwd="/tmp/emu-home", preexec_fn=lambda: (os.setsid(), fcntl.ioctl(slave, termios.TIOCSCTTY, 1)))
        p.wait()

srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", portno)); srv.listen(5)
print("socket://127.0.0.1:%d" % portno, flush=True)
threading.Thread(target=device, daemon=True).start()
while True:
    conn, _ = srv.accept()
    conn.setblocking(False)
    outbuf = b""
    closed = False
    while not (closed and not outbuf):
        rlist = ([conn] if not closed else []) + ([master] if len(outbuf) < 1 << 20 else [])
        wlist = [conn] if outbuf else []
        r, w, _ = select.select(rlist, wlist, [], 0.5)
        try:
            if master in r:
                outbuf += os.read(master, 65536)
            if conn in w:
                sent = conn.send(outbuf)
                outbuf = outbuf[sent:]
            if conn in r:
                d = conn.recv(65536)
                if not d:
                    closed = True
                else:
                    os.write(master, d)                  # ввод для «устройства» — через ведущую сторону pty
        except (BlockingIOError, InterruptedError):
            continue
        except (BrokenPipeError, ConnectionResetError, OSError):
            break
    conn.close()
    # пока клиента нет — освобождаем очередь ядра pty, чтобы «устройство» не застряло на записи
    while True:
        r, _, _ = select.select([master], [], [], 0.2)
        if not r:
            break
        try:
            os.read(master, 65536)
        except OSError:
            break
