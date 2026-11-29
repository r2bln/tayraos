#!/usr/bin/env python3
"""Проверка на устройстве (от root, make test-input): наб → funkeymonkey + pyrainput → мышь.

Через uinput создаётся виртуальный наб; его получает отдельный экземпляр funkeymonkey с плагином
pyrainput (не служба). Наб отклоняется, и проверяется, что из виртуальной «pyraInput Mouse» выходят
ожидаемые события мыши, а если на устройстве работает X — что курсор в нём реально сдвигается
(XWarpPointer/XQueryPointer через libX11). Код выхода ненулевой, если хоть одна проверка провалилась.

Ожидания — из overlay/etc/pyrainput.cfg: левый набор двигает курсор, правый влево/вправо щёлкает,
вверх/вниз крутит колесо; курсор стоит, пока набор отклонён меньше mouse.deadzone (50)."""
import ctypes
import ctypes.util
import fcntl
import os
import re
import struct
import subprocess
import sys
import time

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
REL_X, REL_Y, REL_WHEEL, REL_WHEEL_HI_RES = 0, 1, 8, 11
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_SET_EVBIT, UI_SET_ABSBIT = 0x40045564, 0x40045567
EVENT = struct.Struct("=IIHHi")            # struct input_event на 32-битном ARM: 16 байт
MOUSE = "pyraInput Mouse"
FKM = ["/usr/bin/funkeymonkey", "-p", "/usr/lib/funkeymonkey/libpyrainput.so", "-X", "config=/etc/pyrainput.cfg"]
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, (" — " + detail) if detail else ""), flush=True)


def devices():
    """имя → словарь устройства из /proc/bus/input/devices (path — event-устройство)."""
    out = {}
    for block in open("/proc/bus/input/devices").read().split("\n\n"):
        d = {}
        for line in block.splitlines():
            if line.startswith("N: Name="):
                d["name"] = line[9:].strip().strip('"')
            elif line.startswith("H: Handlers="):
                m = re.search(r"(event\d+)", line)
                if m:
                    d["path"] = "/dev/input/" + m.group(1)
        if d.get("name") and d.get("path"):
            out[d["name"]] = d
    return out


def wait_device(name, timeout=5):
    """Дождаться устройства и дать udev и X секунду на то, чтобы увидеть его."""
    end = time.time() + timeout
    while time.time() < end:
        d = devices().get(name)
        if d:
            time.sleep(1)
            return d
        time.sleep(0.1)
    sys.exit("!! устройство %r не появилось" % name)


def emit(fd, etype, code, value):
    os.write(fd, EVENT.pack(0, 0, etype, code, value) + EVENT.pack(0, 0, EV_SYN, 0, 0))


def collect(fd, seconds):
    """События с устройства за секунд seconds: список (type, code, value)."""
    out, end = [], time.time() + seconds
    while time.time() < end:
        try:
            data = os.read(fd, EVENT.size * 64)
        except BlockingIOError:
            data = b""
        out += [EVENT.unpack(data[i:i + EVENT.size])[2:] for i in range(0, len(data), EVENT.size)]
        time.sleep(0.02)
    return out


def evs(events, etype, code):
    return [v for t, c, v in events if (t, c) == (etype, code)]


def session_x():
    """(дисплей, XAUTHORITY) сессии пользователя; None, если X не работает."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if open("/proc/%s/comm" % pid).read().strip() != "xfce4-session":
                continue
            env = open("/proc/%s/environ" % pid, "rb").read().split(b"\0")
        except OSError:
            continue
        d = dict(e.split(b"=", 1) for e in env if b"=" in e)
        if b"DISPLAY" in d:
            return d[b"DISPLAY"].decode(), d.get(b"XAUTHORITY", b"").decode()
    return None


class X:
    """Курсор в X: минимальные обёртки libX11 без python-xlib."""
    def __init__(self, display, authority):
        if authority:
            os.environ["XAUTHORITY"] = authority
        self.x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x11.XWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong] + [ctypes.c_int] * 4
        self.x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.POINTER(ctypes.c_ulong)] * 2 \
            + [ctypes.POINTER(ctypes.c_int)] * 4 + [ctypes.POINTER(ctypes.c_uint)]
        self.x11.XQueryPointer.restype = ctypes.c_int
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.dpy = self.x11.XOpenDisplay(display.encode())
        if not self.dpy:
            raise OSError("XOpenDisplay(%s)" % display)
        self.root = self.x11.XDefaultRootWindow(self.dpy)

    def close(self):
        self.x11.XFlush(self.dpy)

    def warp(self, x, y):
        self.x11.XWarpPointer(self.dpy, 0, self.root, 0, 0, 0, 0, x, y)
        self.x11.XFlush(self.dpy)

    def pointer(self):
        r = [ctypes.c_ulong(), ctypes.c_ulong()] + [ctypes.c_int() for _ in range(4)] + [ctypes.c_uint()]
        ok = self.x11.XQueryPointer(self.dpy, self.root, *(ctypes.byref(a) for a in r))
        return (r[4].value, r[5].value) if ok else None


def start(path, role):
    """Отдельный экземпляр демона на виртуальном набе (path) с ролью role → (процесс, fd мыши)."""
    while MOUSE in devices():                  # виртуальные устройства прошлых экземпляров и службы
        time.sleep(0.2)
    proc = subprocess.Popen(FKM[:1] + ["-i", path, "-r", str(role)] + FKM[1:],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        mouse = wait_device(MOUSE)
    finally:
        if proc.poll() is not None:
            print(proc.stderr.read().decode(errors="replace"))
    time.sleep(0.5)
    return proc, os.open(mouse["path"], os.O_RDONLY | os.O_NONBLOCK)


def stop(proc, mouse):
    proc.terminate()
    proc.wait()
    os.close(mouse)


def real_nub(name="nub0"):
    """(мин, макс) оси X настоящего наба; (−255, 255), если его нет."""
    try:
        fd = os.open(devices()[name]["path"], os.O_RDONLY | os.O_NONBLOCK)
    except (KeyError, OSError):
        return -255, 255
    # EVIOCGABS(ABS_X) = _IOC(READ, 'E', 0x40, 24)
    # struct input_absinfo: value, minimum, maximum, fuzz, flat, resolution
    info = fcntl.ioctl(fd, 0x80000000 | (24 << 16) | (ord("E") << 8) | 0x40, bytearray(24), False)
    os.close(fd)
    _, minimum, maximum = struct.unpack("=3i", info[:12])
    return minimum, maximum


def main():
    help_ = subprocess.run(["/usr/bin/funkeymonkey", "--help"], capture_output=True, text=True)
    print("ядро %s; funkeymonkey: %s" % (os.uname().release, help_.stdout.splitlines()[0].strip() if help_.stdout else "не запускается"))
    lo, hi = real_nub()
    print("настоящий набор nub0: ABS_X %d..%d; тестовый — с тем же диапазоном" % (lo, hi))
    far = hi * 4 // 5                         # сильное отклонение, достижимое на настоящем набе
    nub = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(nub, UI_SET_EVBIT, EV_SYN)
    fcntl.ioctl(nub, UI_SET_EVBIT, EV_ABS)
    for axis in (0, 1):
        fcntl.ioctl(nub, UI_SET_ABSBIT, axis)
    # uinput_user_dev: name[80], id (bus USB, vendor, product, version), ff_effects_max, absmax/min/fuzz/flat[64]
    os.write(nub, struct.pack("=80s4Hi64i64i64i64i", b"tayraos test nub", 0x06, 1, 1, 1, 0,
                              *([hi] * 64), *([lo] * 64), *([0] * 64), *([0] * 64)))
    fcntl.ioctl(nub, UI_DEV_CREATE)
    test = wait_device("tayraos test nub")
    print("виртуальный наб: %s" % test["path"])
    def set_axis(axis, value, drain=True):
        """Отклонить тестовый набор и (drain) отбросить события, отправленные по прежнему положению:
        демон шлёт по событию каждые 16 мс, и то, что успело накопиться до переключения, в зачёт не идёт.
        Нажатия кнопок приходят одним событием — после них буфер не очищается."""
        emit(nub, EV_ABS, axis, value)
        time.sleep(0.04)
        while drain:
            try:
                os.read(mouse, EVENT.size * 64)
            except BlockingIOError:
                break

    def mouse_rel(seconds):
        """События REL_X и REL_Y мыши за секунд seconds."""
        e = collect(mouse, seconds)
        return evs(e, EV_REL, REL_X), evs(e, EV_REL, REL_Y)

    try:
        # ---- левый набор (роль 0): движение курсора ----
        proc, mouse = start(test["path"], 0)
        collect(mouse, 0.3)                                   # SYN_REPORT при создании устройства
        set_axis(0, far)
        x, y = mouse_rel(0.25)
        check("левый набор вправо → REL_X > 0", x and min(x) > 0 and not y, "%d событий, значения %s" % (len(x), sorted(set(x))[:4]))
        set_axis(0, -far)
        x, y = mouse_rel(0.25)
        check("левый набор влево → REL_X < 0", x and max(x) < 0 and not y, "%d событий" % len(x))
        set_axis(0, 0)
        set_axis(1, far)
        x, y = mouse_rel(0.25)
        check("левый набор вниз → REL_Y > 0", y and min(y) > 0 and not x, "%d событий" % len(y))
        set_axis(1, 0)
        x, y = mouse_rel(0.3)
        check("набор в покое → курсор стоит", not x and not y, "%d событий" % (len(x) + len(y)))
        set_axis(0, 30)                                       # меньше mouse.deadzone (50)
        x, y = mouse_rel(0.25)
        check("отклонение 30 < mouse.deadzone → курсор стоит", not x and not y, "%d событий" % (len(x) + len(y)))
        set_axis(0, 0)

        s = session_x()
        if s:
            try:
                x11 = X(*s)
            except OSError as e:
                print("X недоступен (%s) — курсор не проверяется" % e)
                x11 = None
            if x11:
                x11.warp(200, 300)
                time.sleep(0.3)
                p0 = x11.pointer()
                emit(nub, EV_ABS, 0, far)                     # вправо полсекунды
                time.sleep(0.5)
                emit(nub, EV_ABS, 0, 0)
                time.sleep(0.3)
                p1 = x11.pointer()
                check("X: левый набор двигает курсор вправо", p0 and p1 and p1[0] > p0[0] + 5, "%s → %s" % (p0, p1))
                x11.close()
        else:
            print("X-сессии нет — курсор не проверяется")
        stop(proc, mouse)

        # ---- правый набор (роль 1): кнопки и колесо ----
        proc, mouse = start(test["path"], 1)
        collect(mouse, 0.3)
        set_axis(0, far, drain=False)
        e = collect(mouse, 0.2)
        check("правый набор вправо → правая кнопка нажата", evs(e, EV_KEY, BTN_RIGHT) == [1] and not evs(e, EV_REL, REL_X))
        set_axis(0, 0, drain=False)
        check("правый набор отпущен → правая кнопка отпущена", evs(collect(mouse, 0.2), EV_KEY, BTN_RIGHT) == [0])
        set_axis(0, -far, drain=False)
        check("правый набор влево → левая кнопка нажата", evs(collect(mouse, 0.2), EV_KEY, BTN_LEFT) == [1])
        set_axis(0, 0)
        collect(mouse, 0.2)
        set_axis(1, far)
        w = evs(collect(mouse, 0.2), EV_REL, REL_WHEEL)
        check("правый набор вниз → колесо вниз (REL_WHEEL < 0)", w and max(w) < 0, "%d событий" % len(w))
        set_axis(1, 0)
        collect(mouse, 0.2)
        set_axis(1, -far)
        w = evs(collect(mouse, 0.2), EV_REL, REL_WHEEL)
        check("правый набор вверх → колесо вверх (REL_WHEEL > 0)", w and min(w) > 0, "%d событий" % len(w))
        set_axis(1, 0)
        check("набор в покое → колесо стоит", not evs(collect(mouse, 0.25), EV_REL, REL_WHEEL))
        stop(proc, mouse)
    finally:
        fcntl.ioctl(nub, UI_DEV_DESTROY)
        os.close(nub)
    print("ИТОГ: %d из %d проверок пройдено" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
