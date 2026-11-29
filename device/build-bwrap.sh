#!/bin/bash
# Pyra, 29.11.2026: пересобрать bubblewrap 0.13.1 с откатом для старых ядер.
# Штатный пакет Arch собран с assume_kernel >= 5.12: вызывает mount_setattr() без отката, а здесь
# ядро 5.6 — «Function not implemented». Из-за этого glycin (декодер изображений GTK3) не может
# запустить песочницу, и любая GTK-программа падает на первой пиктограмме.
# (заголовки libcap в Arch входят в сам пакет libcap, отдельного -devel нет; meson больше не входит в base-devel)
# Результат — /usr/local/bin/bwrap (перекрывает /usr/bin/bwrap через PATH).
set -euo pipefail
V=0.13.1
SUM=0e85c8702248b8dd64144f594147553650cdd0e4c951690345faace79c217c4d
echo "== $(date '+%T') инструменты сборки"
ls /usr/include/sys/capability.h >/dev/null || pacman -S --noconfirm --needed libcap >/dev/null 2>&1
pacman -S --noconfirm --needed base-devel meson libcap > /root/build-pkg.log 2>&1 || { echo "!! pacman"; exit 2; }
mkdir -p /root/build && cd /root/build
echo "== $(date '+%T') исходники"
[ -f bubblewrap-$V.tar.xz ] || curl -sSL -o bubblewrap-$V.tar.xz "https://github.com/containers/bubblewrap/releases/download/v$V/bubblewrap-$V.tar.xz"
echo "$SUM  bubblewrap-$V.tar.xz" | sha256sum -c --strict
rm -rf bubblewrap-$V; tar xf bubblewrap-$V.tar.xz; cd bubblewrap-$V
echo "== $(date '+%T') сборка (assume_kernel=5.6.0)"
rm -rf _build
meson setup _build --prefix=/usr/local --buildtype=release -Dassume_kernel=5.6.0 > /root/build-meson.log 2>&1 || { echo "!! meson"; tail -5 /root/build-meson.log; exit 3; }
ninja -C _build > /root/build-ninja.log 2>&1 || { echo "!! ninja"; tail -8 /root/build-ninja.log; exit 4; }
install -m 755 _build/bwrap /usr/local/bin/bwrap
/usr/local/bin/bwrap --version
echo "== $(date '+%T') проверка: песочница с теми же узлами, что у glycin (в настоящем корне /lib и /bin — символические ссылки на usr)"
/usr/local/bin/bwrap --unshare-all --die-with-parent --chdir / --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/bin /bin \
  --dev /dev --proc /proc --ro-bind-try /etc/ld.so.cache /etc/ld.so.cache --ro-bind-try /nix/store /nix/store \
  --tmpfs /tmp-home --tmpfs /tmp-run --clearenv --setenv HOME /tmp-home \
  -- /bin/sh -c '[ "$(ls /usr/bin | wc -l)" -gt 1000 ] && ! touch /usr/x 2>/dev/null' && echo "BWRAP-OK"
cd /root && rm -rf /root/build/bubblewrap-$V
echo "BUILD-DONE"
