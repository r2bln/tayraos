#!/usr/bin/env python3
"""Проверка на устройстве (от root, make test-input): система ввода Pyra через funkeymonkey + pyrainput —
набы, клавиатура, кнопки.

Через uinput создаются виртуальные набор, клавиатура и кнопки; их получает отдельный экземпляр
funkeymonkey (не служба — настоящие устройства он не захватывает). Проверяется, что из виртуальных
устройств «pyraInput …» выходят ожидаемые события, а если на устройстве работает X — что курсор в нём
реально двигается и клавиши доходят (XWarpPointer/XQueryPointer/XQueryKeymap через libX11). Код выхода
ненулевой, если хоть одна проверка провалилась.

Ожидания — из overlay/etc/pyrainput.cfg и карты клавиш pyrainput (pyraKeyMap.cpp):
- левый набор двигает курсор, правый влево/вправо щёлкает, вверх/вниз крутит колесо; курсор стоит,
  пока набор отклонён меньше mouse.deadzone (50);
- клавиша без Fn проходит как есть; с Fn (верхняя левая плечевая кнопка, KEY_RIGHTMETA) выходит код
  слоя Fn (Fn+1 → F1, Fn+A → KEY_QUESTION), а сам Fn наружу не проходит;
- щелчок левым наба — левая кнопка мыши, правым — правая (в ядре коды щелчков переставлены);
  крестовина и A/B/X/Y идут и на клавиатуру, и на виртуальный геймпад."""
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
BTN_LEFT, BTN_RIGHT, BTN_A = 0x110, 0x111, 0x130
KEY_1, KEY_A, KEY_F1, KEY_QUESTION = 2, 30, 59, 214      # коды linux/input-event-codes.h
KEY_HOME, KEY_UP, KEY_RIGHTMETA = 102, 103, 125
REL_X, REL_Y, REL_WHEEL = 0, 1, 8
ABS_X, ABS_Y, ABS_HAT0Y = 0, 1, 0x11
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
EVENT = struct.Struct("=IIHHi")            # struct input_event на 32-битном ARM: 16 байт
VIRT = {"mouse": "pyraInput Mouse", "keyboard": "pyraInput keyboard", "gamepad": "pyraInput Gamepad"}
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


def key(fd, code, value=None):
    """Нажать (value=1), отпустить (0) или нажать-и-отпустить (None) клавишу."""
    if value is not None:
        emit(fd, EV_KEY, code, value)
        return
    emit(fd, EV_KEY, code, 1)
    time.sleep(0.03)
    emit(fd, EV_KEY, code, 0)


def drain(fd):
    """Прочесть и вернуть всё, что накопилось в буфере устройства."""
    try:
        data = os.read(fd, EVENT.size * 64)
    except BlockingIOError:
        return []
    return [EVENT.unpack(data[i:i + EVENT.size])[2:] for i in range(0, len(data), EVENT.size)]


def collect(fd, seconds):
    """События с устройства за секунд seconds: список (type, code, value)."""
    out, end = [], time.time() + seconds
    while time.time() < end:
        out += drain(fd)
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
    """Курсор и клавиатура в X: минимальные обёртки libX11 без python-xlib."""
    def __init__(self, display, authority):
        if authority:
            os.environ["XAUTHORITY"] = authority
        self.x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        u32p, i32p = ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x11.XWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong] + [ctypes.c_int] * 4
        self.x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [u32p] * 2 + [i32p] * 4 + [ctypes.POINTER(ctypes.c_uint)]
        self.x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char)]
        self.x11.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p] + [ctypes.c_uint] * 3
        self.x11.XkbKeycodeToKeysym.restype = ctypes.c_ulong
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.dpy = self.x11.XOpenDisplay(display.encode())
        if not self.dpy:
            raise OSError("XOpenDisplay(%s)" % display)
        self.root = self.x11.XDefaultRootWindow(self.dpy)

    def warp(self, x, y):
        self.x11.XWarpPointer(self.dpy, 0, self.root, 0, 0, 0, 0, x, y)
        self.x11.XFlush(self.dpy)

    def pointer(self):
        r = [ctypes.c_ulong(), ctypes.c_ulong()] + [ctypes.c_int() for _ in range(4)] + [ctypes.c_uint()]
        ok = self.x11.XQueryPointer(self.dpy, self.root, *(ctypes.byref(a) for a in r))
        return (r[4].value, r[5].value) if ok else None

    def key_down(self, keycode):
        """нажата ли клавиша (код X = код ядра + 8) на основной клавиатуре сервера"""
        state = ctypes.create_string_buffer(32)
        self.x11.XQueryKeymap(self.dpy, state)
        return bool(state.raw[keycode // 8] >> (keycode % 8) & 1)

    def keysym(self, keycode):
        return self.x11.XkbKeycodeToKeysym(self.dpy, keycode, 0, 0)


def uinput(name, keys=(), axes=None):
    """Создать устройство uinput: клавиши keys, оси axes = {код: (мин, макс)} → (fd, словарь устройства)."""
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
    if keys:
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        for k in keys:
            fcntl.ioctl(fd, UI_SET_KEYBIT, k)
    absmax, absmin = [0] * 64, [0] * 64
    for axis, (lo, hi) in (axes or {}).items():
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
        fcntl.ioctl(fd, UI_SET_ABSBIT, axis)
        absmax[axis], absmin[axis] = hi, lo
    # uinput_user_dev: name[80], id (bus USB, vendor, product, version), ff_effects_max, absmax/min/fuzz/flat[64]
    os.write(fd, struct.pack("=80s4Hi64i64i64i64i", name.encode(), 0x06, 1, 1, 1, 0,
                             *absmax, *absmin, *([0] * 64), *([0] * 64)))
    fcntl.ioctl(fd, UI_DEV_CREATE)
    return fd, wait_device(name)


def real_nub(name="nub0"):
    """(мин, макс) оси X настоящего наба; (−256, 256), если его нет."""
    try:
        fd = os.open(devices()[name]["path"], os.O_RDONLY | os.O_NONBLOCK)
    except (KeyError, OSError):
        return -256, 256
    # EVIOCGABS(ABS_X) = _IOC(READ, 'E', 0x40, 24)
    # struct input_absinfo: value, minimum, maximum, fuzz, flat, resolution
    info = fcntl.ioctl(fd, 0x80000000 | (24 << 16) | (ord("E") << 8) | 0x40, bytearray(24), False)
    os.close(fd)
    _, minimum, maximum = struct.unpack("=3i", info[:12])
    return minimum, maximum


def start(inputs):
    """Отдельный экземпляр демона на виртуальных устройствах inputs = [(путь, роль), …] → (процесс, fd
    виртуальных устройств по ключам VIRT)."""
    while any(n in devices() for n in VIRT.values()):    # виртуальные устройства прошлых экземпляров и службы
        time.sleep(0.2)
    # роли — одним списком в порядке устройств, как в юните службы (повторённый -r не суммируется)
    args = FKM[:1] + [a for path, _ in inputs for a in ("-i", path)] + ["-r", ",".join(str(r) for _, r in inputs)]
    proc = subprocess.Popen(args + FKM[1:], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    virt = {k: wait_device(n) for k, n in VIRT.items()}
    time.sleep(0.5)
    return proc, {k: os.open(d["path"], os.O_RDONLY | os.O_NONBLOCK) for k, d in virt.items()}


def stop(proc, fd):
    proc.terminate()
    proc.wait()
    for f in fd.values():
        os.close(f)


def main():
    help_ = subprocess.run([FKM[0], "--help"], capture_output=True, text=True)
    print("ядро %s; funkeymonkey: %s" % (os.uname().release, help_.stdout.splitlines()[0].strip() if help_.stdout else "не запускается"))
    lo, hi = real_nub()
    print("настоящий набор nub0: ABS_X %d..%d; тестовый — с тем же диапазоном" % (lo, hi))
    far = hi * 4 // 5                         # сильное отклонение, достижимое на настоящем набе
    nub, test_nub = uinput("tayraos test nub", axes={ABS_X: (lo, hi), ABS_Y: (lo, hi)})
    kbd, test_kbd = uinput("tayraos test keyboard", keys=[KEY_1, KEY_A])
    btn, test_btn = uinput("tayraos test buttons", keys=[KEY_RIGHTMETA, KEY_HOME, KEY_UP, BTN_LEFT, BTN_RIGHT])
    print("виртуальные устройства: %s" % ", ".join(d["path"] for d in (test_nub, test_kbd, test_btn)))

    s = session_x()
    x11 = None
    if s:
        try:
            x11 = X(*s)
        except OSError as e:
            print("X недоступен (%s) — курсор и клавиатура в X не проверяются" % e)
    else:
        print("X-сессии нет — курсор и клавиатура в X не проверяются")

    try:
        # ---- левый набор (роль 0): движение курсора ----
        proc, fd = start([(test_nub["path"], 0)])
        mouse = fd["mouse"]
        collect(mouse, 0.3)                                  # SYN_REPORT при создании устройства

        def set_axis(axis, value, drain_first=True):
            """Отклонить тестовый набор и (drain_first) отбросить события, отправленные по прежнему
            положению: демон шлёт по событию каждые 16 мс, и накопившееся до переключения в зачёт не идёт.
            Нажатия кнопок приходят одним событием — после них буфер не очищается."""
            emit(nub, EV_ABS, axis, value)
            time.sleep(0.04)
            while drain_first and drain(mouse):
                pass

        def mouse_rel(seconds):
            """События REL_X и REL_Y мыши за секунд seconds."""
            e = collect(mouse, seconds)
            return evs(e, EV_REL, REL_X), evs(e, EV_REL, REL_Y)

        set_axis(ABS_X, far)
        x, y = mouse_rel(0.25)
        check("левый набор вправо → REL_X > 0", x and min(x) > 0 and not y, "%d событий, значения %s" % (len(x), sorted(set(x))[:4]))
        set_axis(ABS_X, -far)
        x, y = mouse_rel(0.25)
        check("левый набор влево → REL_X < 0", x and max(x) < 0 and not y, "%d событий" % len(x))
        set_axis(ABS_X, 0)
        set_axis(ABS_Y, far)
        x, y = mouse_rel(0.25)
        check("левый набор вниз → REL_Y > 0", y and min(y) > 0 and not x, "%d событий" % len(y))
        set_axis(ABS_Y, 0)
        x, y = mouse_rel(0.3)
        check("набор в покое → курсор стоит", not x and not y, "%d событий" % (len(x) + len(y)))
        set_axis(ABS_X, 30)                                  # меньше mouse.deadzone (50)
        x, y = mouse_rel(0.25)
        check("отклонение 30 < mouse.deadzone → курсор стоит", not x and not y, "%d событий" % (len(x) + len(y)))
        if x11:
            x11.warp(200, 300)
            time.sleep(0.3)
            p0 = x11.pointer()
            emit(nub, EV_ABS, ABS_X, far)                    # вправо полсекунды
            time.sleep(0.5)
            emit(nub, EV_ABS, ABS_X, 0)
            time.sleep(0.3)
            p1 = x11.pointer()
            check("X: левый набор двигает курсор вправо", p0 and p1 and p1[0] > p0[0] + 5, "%s → %s" % (p0, p1))
        stop(proc, fd)

        # ---- правый набор (роль 1): кнопки и колесо ----
        proc, fd = start([(test_nub["path"], 1)])
        mouse = fd["mouse"]
        collect(mouse, 0.3)
        set_axis(ABS_X, far, drain_first=False)
        e = collect(mouse, 0.2)
        check("правый набор вправо → правая кнопка нажата", evs(e, EV_KEY, BTN_RIGHT) == [1] and not evs(e, EV_REL, REL_X))
        set_axis(ABS_X, 0, drain_first=False)
        check("правый набор отпущен → правая кнопка отпущена", evs(collect(mouse, 0.2), EV_KEY, BTN_RIGHT) == [0])
        set_axis(ABS_X, -far, drain_first=False)
        check("правый набор влево → левая кнопка нажата", evs(collect(mouse, 0.2), EV_KEY, BTN_LEFT) == [1])
        set_axis(ABS_X, 0)
        collect(mouse, 0.2)
        set_axis(ABS_Y, far)
        w = evs(collect(mouse, 0.2), EV_REL, REL_WHEEL)
        check("правый набор вниз → колесо вниз (REL_WHEEL < 0)", w and max(w) < 0, "%d событий" % len(w))
        set_axis(ABS_Y, 0)
        collect(mouse, 0.2)
        set_axis(ABS_Y, -far)
        w = evs(collect(mouse, 0.2), EV_REL, REL_WHEEL)
        check("правый набор вверх → колесо вверх (REL_WHEEL > 0)", w and min(w) > 0, "%d событий" % len(w))
        set_axis(ABS_Y, 0)
        check("набор в покое → колесо стоит", not evs(collect(mouse, 0.25), EV_REL, REL_WHEEL))
        stop(proc, fd)

        # ---- клавиатура (роль 2) и кнопки (роль 3): как в PyraOS ----
        proc, fd = start([(test_nub["path"], 0), (test_kbd["path"], 2), (test_btn["path"], 3)])
        mouse, vkb, pad = fd["mouse"], fd["keyboard"], fd["gamepad"]
        key(kbd, KEY_A)
        e = collect(vkb, 0.2)
        check("A без Fn проходит на виртуальную клавиатуру как есть", evs(e, EV_KEY, KEY_A) == [1, 0])
        key(btn, KEY_RIGHTMETA, 1)                            # верхняя левая плечевая кнопка = Fn
        time.sleep(0.05)
        drain(vkb)
        key(kbd, KEY_A)
        e = collect(vkb, 0.2)
        check("Fn+A → код слоя Fn (KEY_QUESTION); Fn наружу не проходит",
              evs(e, EV_KEY, KEY_QUESTION) == [1, 0] and not evs(e, EV_KEY, KEY_A) and not evs(e, EV_KEY, KEY_RIGHTMETA),
              "события клавиатуры %s" % [c for t, c, v in e if t == EV_KEY])
        key(kbd, KEY_1)
        check("Fn+1 → F1", evs(collect(vkb, 0.2), EV_KEY, KEY_F1) == [1, 0])
        key(btn, KEY_RIGHTMETA, 0)
        collect(vkb, 0.1)
        key(kbd, KEY_1)
        check("1 без Fn проходит как есть", evs(collect(vkb, 0.2), EV_KEY, KEY_1) == [1, 0])
        key(btn, BTN_RIGHT)                                   # в ядре щелчку левого наба дан код BTN_RIGHT
        e = collect(mouse, 0.2)
        check("щелчок левым набом → левая кнопка мыши", evs(e, EV_KEY, BTN_LEFT) == [1, 0],
              "мышь %s, клавиатура %s, геймпад %s" % (e, collect(vkb, 0.01), collect(pad, 0.01)))
        key(btn, BTN_LEFT)
        e = collect(mouse, 0.2)
        check("щелчок правым набом → правая кнопка мыши", evs(e, EV_KEY, BTN_RIGHT) == [1, 0], "мышь %s" % e)
        emit(btn, EV_KEY, KEY_UP, 1)
        hat = evs(collect(pad, 0.2), EV_ABS, ABS_HAT0Y)
        emit(btn, EV_KEY, KEY_UP, 0)
        check("крестовина вверх → геймпад, ABS_HAT0Y = −65535", hat == [-65535], str(hat))
        check("крестовина отпущена → геймпад, ABS_HAT0Y = 0", evs(collect(pad, 0.2), EV_ABS, ABS_HAT0Y) == [0])
        key(btn, KEY_HOME)                                    # кнопка A
        kb = evs(collect(vkb, 0.2), EV_KEY, KEY_HOME)
        gp = evs(collect(pad, 0.2), EV_KEY, BTN_A)
        check("кнопка A → клавиша Home и кнопка геймпада BTN_A", kb == [1, 0] and gp == [1, 0],
              "клавиатура %s, геймпад %s" % (kb, gp))
        if x11:
            emit(kbd, EV_KEY, KEY_A, 1)
            time.sleep(0.2)
            pressed = x11.key_down(KEY_A + 8)                 # коды X = коды ядра + 8
            emit(kbd, EV_KEY, KEY_A, 0)
            time.sleep(0.2)
            check("X: клавиша A из демона доходит до X", pressed and not x11.key_down(KEY_A + 8))
            sym_a, sym_f1 = x11.keysym(KEY_A + 8), x11.keysym(KEY_F1 + 8)
            check("X: раскладка pyra — A даёт «a», код слоя Fn для Fn+1 даёт F1",
                  sym_a == ord("a") and sym_f1 == 0xffbe, "keysym: %x, %x" % (sym_a, sym_f1))
        stop(proc, fd)
    finally:
        for ufd in (nub, kbd, btn):
            fcntl.ioctl(ufd, UI_DEV_DESTROY)
            os.close(ufd)
    print("ИТОГ: %d из %d проверок пройдено" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
