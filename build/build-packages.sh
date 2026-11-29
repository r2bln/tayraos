#!/bin/bash
# Собрать в контейнере пакеты Arch ARM (armv7h) из исходников — то, чего в репозиториях Arch ARM нет:
#   funkeymonkey            0.1.2   демон evdev/uinput (https://dev.pyra-handheld.com/packages/funkeymonkey)
#   funkeymonkey-pyrainput  0.1.19  его плагин: система ввода Pyra — набы как мышь, слои клавиатуры,
#                                   виртуальный геймпад. Служба и /etc/pyrainput.cfg — в overlay/
#   docker run --rm -v "$PWD:/w" tayraos-build bash /w/build/build-packages.sh      (make packages)
#
# Кросс-компиляция (gcc 12 armhf из контейнера, glibc 2.36): на устройстве glibc новее, старые
# бинарники на нём работают. Исходники — только checkout по коммитам из locks/inputs.lock.json,
# сверка в начале скрипта. Ничего из скачанного на хосте не запускается; cmake, компилятор и
# qemu-user для проверки — в контейнере. Дата пакета — время коммита, поэтому повторная сборка
# даёт те же байты (сверка с manifests/packages.sha256 — в make verify). Готовые пакеты — в
# /w/out/packages.
set -euo pipefail

HOST_UID="${HOST_UID:-1000}"
HOST_GID="${HOST_GID:-1000}"
SRC=/w/downloads/git
WORK=/build/packages            # вне подключённого каталога: на хосте не остаётся файлов root
OUT=/w/out/packages
TRIPLET=arm-linux-gnueabihf
JOBS=$(nproc)
mkdir -p "$OUT"
exec > >(tee "$OUT/build-packages.log") 2>&1

echo "== 1. сверка исходников с замком"
python3 /w/build/fetch.py --verify
rm -rf "$WORK"; mkdir -p "$WORK"

configure() {   # $1 — исходники, $2 — каталог сборки, остальное — определения CMake
    local src=$1 bld=$2; shift 2
    # сборка отдельно от исходников: checkout в downloads/ не трогается.
    # -ffile-prefix-map: пути исходников не попадают в бинарник (и в __FILE__), сборки из разных
    # каталогов совпадают; relro/now и as-needed — как у пакетов Arch
    cmake -S "$src" -B "$bld" -G "Unix Makefiles" "$@" \
        -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=arm \
        -DCMAKE_C_COMPILER="$TRIPLET-gcc" -DCMAKE_CXX_COMPILER="$TRIPLET-g++" \
        -DCMAKE_FIND_ROOT_PATH=/usr/$TRIPLET -DCMAKE_FIND_ROOT_PATH_MODE_PROGRAM=NEVER \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
        -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG -ffile-prefix-map=$src=" \
        -DCMAKE_EXE_LINKER_FLAGS="-Wl,--as-needed,-z,relro,-z,now" \
        -DCMAKE_SHARED_LINKER_FLAGS="-Wl,--as-needed,-z,relro,-z,now" \
        > "$bld.configure.log" 2>&1 || { tail -40 "$bld.configure.log"; exit 1; }
}

build() {       # $1 — каталог сборки, $2 — цель
    local bld=$1; cmake --build "$bld" --target "$2" -j"$JOBS" > "$bld.build.log" 2>&1 \
        || { echo "!! сборка $2 не удалась, конец журнала:"; grep -nE 'error|Error' "$bld.build.log" | head -20; tail -25 "$bld.build.log"; exit 1; }
    { grep -E 'warning:' "$bld.build.log" || true; } | sed 's/^[^ ]*\/\([^\/]*\.[ch]*pp*\):/\1:/' | sort -u | head -12 | sed 's/^/   предупреждение: /'
}

version() {     # версия пакета из первой строки debian/changelog: «name (1.2-3) unstable; …» → 1.2-3
    sed -n '1s/^[^(]*(\([^)]*\)).*/\1/p' "$1"
}

pack() {        # $1 — имя, $2 — версия (pkgver с релизом), $3 — stage; остальное — ключи mkpkg.py
    local name=$1 ver=$2 stage=$3; shift 3
    local pkg="$OUT/$name-$ver-armv7h.pkg.tar.zst" list=() f
    # файлы по алфавиту: порядок в пакете не зависит от файловой системы
    while IFS= read -r f; do list+=("$f"); done < <(find "$stage" -type f -printf "%p:%P\n" | sort)
    python3 /w/tools/mkpkg.py "$pkg" --name "$name" --ver "$ver" "$@" "${list[@]}"
}

echo "== 2. funkeymonkey $(version "$SRC/funkeymonkey/debian/changelog")"
FKM=$SRC/funkeymonkey
configure "$FKM" "$WORK/fkm-build"
build "$WORK/fkm-build" funkeymonkey
STAGE=$WORK/stage/funkeymonkey
"$TRIPLET-strip" "$WORK/fkm-build/funkeymonkey"
# У upstream это sbin, но в Arch /usr/sbin — ссылка на bin из пакета filesystem: пакет, владеющий
# таким каталогом, не ставится («exists in filesystem»). Путь как у прочих пакетов Arch — /usr/bin
install -Dm0755 "$WORK/fkm-build/funkeymonkey" "$STAGE/usr/bin/funkeymonkey"
for h in funkeymonkeymodule.h uinputdevice.h evdevdevice.h; do
    install -Dm0644 "$FKM/include/$h" "$STAGE/usr/include/funkeymonkey/$h"
done
install -Dm0644 "$FKM/LICENSE" "$STAGE/usr/share/licenses/funkeymonkey/LICENSE"
install -Dm0644 "$FKM/README.md" "$STAGE/usr/share/doc/funkeymonkey/README.md"

echo "== 3. funkeymonkey-pyrainput $(version "$SRC/funkeymonkey-pyrainput/debian/changelog")"
PYR=$SRC/funkeymonkey-pyrainput
# заголовки funkeymonkey плагин ждёт как <funkeymonkey/…> — берём их из stage-каталога пакета
# funkeymonkey (в Debian их ставит пакет funkeymonkey-dev в /usr/include/funkeymonkey)
configure "$PYR" "$WORK/pyrainput-build" -DCMAKE_CXX_FLAGS="-Wall -I$WORK/stage/funkeymonkey/usr/include"
build "$WORK/pyrainput-build" pyrainput
STAGE=$WORK/stage/funkeymonkey-pyrainput
"$TRIPLET-strip" --strip-unneeded "$WORK/pyrainput-build/libpyrainput.so"
install -Dm0755 "$WORK/pyrainput-build/libpyrainput.so" "$STAGE/usr/lib/funkeymonkey/libpyrainput.so"
install -Dm0644 "$PYR/LICENSE" "$STAGE/usr/share/licenses/funkeymonkey-pyrainput/LICENSE"
install -Dm0644 "$PYR/README.md" "$STAGE/usr/share/doc/funkeymonkey-pyrainput/README.md"

echo "== 4. пакеты (дата — время коммита из замка)"
# git от root в контейнере, а каталог принадлежит пользователю хоста — без safe.directory откажется
SOURCE_DATE_EPOCH="$(git -c safe.directory=* -C "$FKM" log -1 --format=%ct)"
export SOURCE_DATE_EPOCH
FKM_V="$(version "$FKM/debian/changelog")-1"
PYR_V="$(version "$PYR/debian/changelog")-1"
pack funkeymonkey "$FKM_V" "$WORK/stage/funkeymonkey" \
    --desc "Evdev/uinput wrangler with a plugin architecture" --license BSD-2-Clause \
    --url "https://dev.pyra-handheld.com/packages/funkeymonkey"
pack funkeymonkey-pyrainput "$PYR_V" "$WORK/stage/funkeymonkey-pyrainput" \
    --desc "funkeymonkey plugin: the Pyra input system — nubs as a mouse, keyboard layers, virtual gamepad" \
    --license BSD-2-Clause --url "https://dev.pyra-handheld.com/packages/funkeymonkey-pyrainput" \
    --depend "funkeymonkey>=0.1.1"

echo "== 5. проверка: какие библиотеки требуют бинарники"
python3 -I /w/tools/elfcheck.py "$OUT"/*.pkg.tar.zst
echo "== 6. проверка: демон запускается (qemu-user, внутри контейнера)"
qemu-arm-static -L /usr/$TRIPLET "$WORK/stage/funkeymonkey/usr/bin/funkeymonkey" --help | head -4
"$TRIPLET-readelf" -d "$WORK/stage/funkeymonkey-pyrainput/usr/lib/funkeymonkey/libpyrainput.so" \
    | grep -E 'NEEDED|SONAME' | sed -E 's/^[[:space:]]*0x[0-9a-f]+[[:space:]]*\(([A-Z]+)\)[[:space:]]*/\1 /'

(cd "$OUT" && sha256sum *.pkg.tar.zst > SHA256SUMS && cat SHA256SUMS)
chown -R "$HOST_UID:$HOST_GID" "$OUT"
echo "== готово: $OUT"
