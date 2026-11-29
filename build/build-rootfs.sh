#!/bin/bash
# Сборка rootfs Tayra OS (Arch Linux ARM, armv7h) для DragonBox Pyra. Запускается только в контейнере
# сборочной среды (от root внутри контейнера; на хосте прав root не нужно):
#   docker run --rm -v "$PWD:/w" tayraos-build bash /w/build/build-rootfs.sh      (MODE=f2fs по умолчанию)
#
# Дерево rootfs собирается в /build/rootfs (вне подключённого каталога — на хосте не остаётся
# файлов root). Результат — в /w/out/build/$MODE. Входные данные — только скачанные по замку
# locks/inputs.lock.json (downloads/, сверка sha256 в начале скрипта). Ничего из скачанного не запускается: только распаковка.
#
# MODE=f2fs (основной, раскладка как у PyraOS): раздел 1 — ext4 /boot (extlinux, ядра, dtb),
#                                             раздел 2 — f2fs / (снапшот Arch ARM + модули ядер).
# MODE=ext4 (запасной, раскладка из задания):  один раздел ext4, /boot внутри корня.
set -euo pipefail

MODE="${MODE:-f2fs}"
TTY="${TTY:-ttyO2}"
DATE="$(date +%F)"
HOST_UID="${HOST_UID:-1000}"
HOST_GID="${HOST_GID:-1000}"
SNAP=/w/downloads/snapshot/archlinuxarm-base-20241220
. /w/build/env.sh            # UUID, UUID_BOOT, UUID_EXT4, DISK_ID*, размеры — из build/env.sh

K1=5.6.19-daveiii-pyradef-aufs
K2=5.6.19-pyradef
DTB=omap5-letux-cortex15-v5.3+pyra-v5.3.dtb

case "$MODE" in
    f2fs)
        ROOT_LABEL=PYRAARCH; BOOT_LABEL=PYRABOOT; ROOT_PART=02; BOOT_MIB=512; ROOT_MIB=5631
        ROOT_UUID="$UUID"; BOOT_UUID="$UUID_BOOT"; DISK_ID="$DISK_ID"
        LIMIT_MIB=5000 ;;
    ext4)
        ROOT_LABEL=PYRAEXT4; ROOT_PART=01; ROOT_MIB=6143
        ROOT_UUID="$UUID_EXT4"; DISK_ID="$DISK_ID_EXT4"
        LIMIT_MIB=5000 ;;
    *)
        echo "MODE должен быть f2fs или ext4" >&2; exit 2 ;;
esac
OUT=/w/out/build/$MODE
mkdir -p "$OUT"
mkdir -p "$OUT"
exec > >(tee -a "$OUT/build.log") 2>&1
echo "===== build-rootfs: MODE=$MODE, дата $DATE"

echo "== 1. контрольные суммы исходников (замок locks/inputs.lock.json)"
python3 /w/build/fetch.py --verify

echo "== 2. база: снапшот Arch ARM (слои образа, с учётом whiteout-записей OCI)"
rm -rf /build/rootfs /build/k1 /build/k2 /build/ub /build/boot
mkdir -p /build/rootfs
for layer in "$SNAP/layer0.tar.gz" "$SNAP/layer1.tar.gz"; do
    { tar -tzf "$layer" | grep -E '(^|/)\.wh\.' || true; } | while read -r wh; do
        case "$(basename "$wh")" in
            .wh..wh..opq) d="$(dirname "$wh")"; [ "$d" = "." ] || find "/build/rootfs/$d" -mindepth 1 -maxdepth 1 -exec rm -rf {} + ;;
            .wh.*) t="$(dirname "$wh")/$(basename "$wh" | cut -c5-)"; rm -rf "/build/rootfs/${t#./}" ;;
        esac
    done
    tar -xpf "$layer" -C /build/rootfs --numeric-owner --xattrs --xattrs-include='security.capability' \
        --exclude='.wh.*' --exclude='*/.wh.*'
done
echo "   пакетов в базе: $(find /build/rootfs/var/lib/pacman/local -mindepth 1 -maxdepth 1 -type d | wc -l)"
echo "   file capabilities в базе:"; { getcap -r /build/rootfs || true; } | sed 's/^/     /'
getcap /build/rootfs/usr/bin/newuidmap | grep -q 'cap_setuid=ep' || { echo "!! capability newuidmap не восстановилась при распаковке"; exit 4; }
getcap /build/rootfs/usr/bin/newgidmap | grep -q 'cap_setgid=ep' || { echo "!! capability newgidmap не восстановилась при распаковке"; exit 4; }

echo "== 3. ядра, dtb, модули, загрузчик"
dpkg-deb -x "/w/downloads/deb/linux-image-5.6.19-daveiii-pyradef-aufs_5.6.19-daveiii-pyradef-aufs-5_armhf.deb" /build/k1
dpkg-deb -x "/w/downloads/deb/linux-image-5.6.19-pyradef_5.6.19-pyradef-10_armhf.deb" /build/k2
dpkg-deb -x /w/downloads/deb/u-boot-pyra_0.1.5_armhf.deb /build/ub

mkdir -p /build/boot/dtb-daveiii /build/boot/dtb-pyradef /build/boot/extlinux
install -m 0644 "/build/k1/boot/vmlinuz-$K1" "/build/k1/boot/config-$K1" "/build/k1/boot/System.map-$K1" /build/boot/
install -m 0644 "/build/k2/boot/vmlinuz-$K2" "/build/k2/boot/config-$K2" "/build/k2/boot/System.map-$K2" /build/boot/
install -m 0644 "/build/k1/usr/lib/linux-image-$K1/$DTB" /build/boot/dtb-daveiii/
install -m 0644 "/build/k2/usr/lib/linux-image-$K2/$DTB" /build/boot/dtb-pyradef/
mkdir -p /build/rootfs/lib/modules
cp -a "/build/k1/lib/modules/$K1" "/build/k2/lib/modules/$K2" /build/rootfs/lib/modules/

rm -rf /build/rootfs/boot
if [ "$MODE" = f2fs ]; then
    mkdir -m 0755 /build/rootfs/boot          # точка монтирования раздела 1
    PREFIX=""
    TAIL1=""                                   # ядро №1 само дописывает rootfstype=f2fs — корень и есть f2fs
    ROOT_FSTYPE=f2fs
else
    cp -a /build/boot /build/rootfs/boot
    PREFIX=/boot
    TAIL1=" coherent_pool=1M --"               # «--»: зашитое ядром №1 rootfstype=f2fs уходит аргументами в init
    ROOT_FSTYPE=ext4
fi

echo "== 4. extlinux.conf (пути относительно загрузочного раздела: prefix='$PREFIX')"
APPEND="rw rootwait console=tty0 console=$TTY,115200n8 vram=12M omapfb.vram=0:8M,1:4M omapfb.rotate_type=0 omapdss.def_disp=lcd twl4030_charger.allow_usb=1 musb_hdrc.preserve_vbus=1 log_buf_len=8M earlyprintk drm_kms_helper.fbdev_rotation=8 drm.force_hw_rotation"
EXT="$([ "$MODE" = f2fs ] && echo /build/boot || echo /build/rootfs/boot)/extlinux/extlinux.conf"
cat > "$EXT" <<EOF
default daveiii

label daveiii
    menu label Arch Linux ARM — kernel $K1 (линия, проверенная на этом устройстве)
    linux $PREFIX/vmlinuz-$K1
    fdtdir $PREFIX/dtb-daveiii
    append root=PARTUUID=$DISK_ID-$ROOT_PART $APPEND$TAIL1

label pyradef
    menu label Arch Linux ARM — kernel $K2 (сборка поновее)
    linux $PREFIX/vmlinuz-$K2
    fdtdir $PREFIX/dtb-pyradef
    append root=PARTUUID=$DISK_ID-$ROOT_PART $APPEND coherent_pool=1M
EOF
chmod 0644 "$EXT"
cat "$EXT" | sed 's/^/     /'

echo "== 5. настройки системы"
R=/build/rootfs
# fstab: строка корня — по UUID файловой системы (это пользовательский слой; само ядро получает PARTUUID)
BOOTLINE=""; if [ "$MODE" = f2fs ]; then
    BOOTLINE="UUID=$BOOT_UUID  /boot  ext4  defaults,noatime  0 2"
fi
{
    cat "$R/etc/fstab" | grep -E '^#' | grep -vE '^# <file system>'
    echo "# <file system>  <dir>  <type>  <options>  <dump>  <pass>"
    echo "UUID=$ROOT_UUID  /  $ROOT_FSTYPE  defaults,noatime  0 $([ "$MODE" = ext4 ] && echo 1 || echo 0)"
    [ -n "$BOOTLINE" ] && echo "$BOOTLINE"
} > /tmp/fstab.new
mv /tmp/fstab.new "$R/etc/fstab"; chmod 0644 "$R/etc/fstab"
sed 's/^/     /' "$R/etc/fstab" | grep -v '^     #'

echo pyra > "$R/etc/hostname"; chmod 0644 "$R/etc/hostname"
grep -q "127.0.1.1 pyra" "$R/etc/hosts" || echo "127.0.1.1 pyra" >> "$R/etc/hosts"
if [ -f "$R/etc/securetty" ]; then
    grep -qx "$TTY" "$R/etc/securetty" || echo "$TTY" >> "$R/etc/securetty"
    echo "   /etc/securetty: был в снапшоте, дописан $TTY"
else
    printf '# File which lists terminals from which root can log in.\nconsole\n%s\n' "$TTY" > "$R/etc/securetty"
    echo "   /etc/securetty: в снапшоте не было, создан"
fi
mkdir -p "$R/etc/systemd/system/getty.target.wants"
ln -sfn /usr/lib/systemd/system/serial-getty@.service "$R/etc/systemd/system/getty.target.wants/serial-getty@$TTY.service"
: > "$R/etc/machine-id"                       # пустой: systemd создаст свой при первой загрузке
test -s "$R/usr/lib/systemd/systemd" && test -x "$R/usr/lib/systemd/systemd"

# root: в снапшоте пароль заблокирован (root:*). Ставим root/root — как в официальном tarball Arch ARM и в PyraOS.
HASH="$(openssl passwd -6 -salt pyraarch root)"
python3 - "$R/etc/shadow" "$HASH" <<'PYFIX'
import sys
path, h = sys.argv[1], sys.argv[2]
text = open(path).read()
line, sep, rest = text.partition("\n")
assert line.startswith("root:"), line
fields = line.split(":")
assert len(fields) == 9 and fields[2].isdigit(), line      # root:hash:lastchg:min:max:warn:inact:expire:flag
fields[1] = h
open(path, "w").write(":".join(fields) + sep + rest)
PYFIX
grep -qF "root:$HASH:" "$R/etc/shadow"

# systemd новее 257 на ядре 5.6 не работает (планка >= 5.10): не давать pacman его обновить.
sed -i -E 's|^#IgnorePkg\s*=.*$|IgnorePkg   = systemd systemd-libs systemd-sysvcompat|' "$R/etc/pacman.conf"
grep -qE '^IgnorePkg\s*= systemd systemd-libs systemd-sysvcompat' "$R/etc/pacman.conf"
grep -E '^IgnorePkg' "$R/etc/pacman.conf" | sed 's/^/     /'

# pacman 7 запускает загрузку в «песочнице» на Landlock (ядро >= 5.13). На 5.6 она не работает:
# «restricting filesystem access failed because landlock is not supported by the kernel» — найдено в QEMU.
sed -i -E 's|^#DisableSandbox\s*$|DisableSandbox|' "$R/etc/pacman.conf"
grep -qE '^DisableSandbox\s*$' "$R/etc/pacman.conf"
echo "     DisableSandbox — включено (Landlock нет в ядре 5.6)"

# остаток сборки образа: ~/.gnupg того, кто собирал снапшот
rm -rf "$R/root/.gnupg"

if [ "$MODE" = f2fs ]; then
    # sload.f2fs не переносит file capabilities; возвращаем те две, что были в снапшоте, при первой загрузке.
    test -x "$R/usr/sbin/setcap"
    cat > "$R/etc/systemd/system/tayraos-caps.service" <<'UNIT'
[Unit]
Description=Pyra Arch: restore file capabilities that sload.f2fs could not carry (state of Arch's shadow package)
ConditionPathExists=!/var/lib/tayraos-caps.done

[Service]
Type=oneshot
ExecStart=/usr/sbin/setcap cap_setuid=ep /usr/bin/newuidmap
ExecStart=/usr/sbin/setcap cap_setgid=ep /usr/bin/newgidmap
ExecStart=/usr/bin/touch /var/lib/tayraos-caps.done

[Install]
WantedBy=local-fs.target
UNIT
    mkdir -p "$R/etc/systemd/system/local-fs.target.wants"
    ln -sfn /etc/systemd/system/tayraos-caps.service "$R/etc/systemd/system/local-fs.target.wants/tayraos-caps.service"
fi

pkgver() { sed -n '/^%VERSION%$/{n;p;}' "$R/var/lib/pacman/local/$1/desc"; }
SYSV="$(pkgver systemd-257-1)"; GLBV="$(pkgver glibc-2.39+r52+gf8e4623421-1)"; PACV="$(pkgver pacman-7.0.0.r6.gc685ae6-1)"
cat > "$R/etc/tayraos-build-info" <<EOF
tayraos: Arch Linux ARM (armv7h) for DragonBox Pyra — built $DATE
раскладка: $MODE — $( [ "$MODE" = f2fs ] && echo "раздел 1 ext4 /boot (загрузочный), раздел 2 f2fs /" || echo "один раздел ext4 (загрузочный, /)" )
база: ghcr.io/menci/archlinuxarm:base-20241220.12426491116 (linux/arm/v7, digest sha256:c17dbe2a922990afd221d561e6160c3be6923c44e22d9f5d222bb64ddbcb031d)
      pacstrap base из репозитория Arch ARM, сборка GitHub Actions 2024-12-20
systemd $SYSV · glibc $GLBV · pacman $PACV
правки под ядро 5.6: IgnorePkg = systemd systemd-libs systemd-sysvcompat (systemd >= 260 требует ядро >= 5.10);
                    DisableSandbox в pacman.conf (песочница загрузки pacman 7 построена на Landlock, ядро >= 5.13)
ядро №1: $K1 (пакет 5.6.19-daveiii-pyradef-aufs-5, sha256 2f7200775329786ce23f2ebcfa1df04be3ad2b6cf9790cdd27378e6db0fe950b)
ядро №2: $K2 (пакет 5.6.19-pyradef-10, sha256 5ef6ccac6a84c700081cc3c4d3140439210d5dbafbb3c79a52042c79e59e8697)
загрузчик: u-boot-pyra 0.1.5 — U-Boot 2016.11 (Sep 11 2024), sha256 dfcf45398644b8905590db4a9b483cf3989c222d2245930ab5bb2d7b2f93146a
disk-id MBR: 0x$DISK_ID; корень: PARTUUID=$DISK_ID-$ROOT_PART
UUID корня: $ROOT_UUID (метка $ROOT_LABEL)$( [ "$MODE" = f2fs ] && echo "; UUID /boot: $BOOT_UUID (метка $BOOT_LABEL)" )
EOF
chmod 0644 "$R/etc/tayraos-build-info"

echo "== 6. размер дерева"
SIZE_ROOT=$(du -sb /build/rootfs | cut -f1)
SIZE_BOOT=$(du -sb /build/boot | cut -f1)
TOTAL=$(( SIZE_ROOT + SIZE_BOOT ))
echo "   корень: $((SIZE_ROOT / 1048576)) МиБ; boot: $((SIZE_BOOT / 1048576)) МиБ; всего $((TOTAL / 1048576)) МиБ (лимит $LIMIT_MIB)"
[ "$TOTAL" -lt $((LIMIT_MIB * 1048576)) ] || { echo "!! не влезает в лимит — остановка"; exit 3; }
(cd /build/rootfs && find . -printf '%y %m %U %G %s %p %l\n' | LC_ALL=C sort -k6) > "$OUT/rootfs-tree.txt"
(cd /build/boot && find . -printf '%y %m %U %G %s %p %l\n' | LC_ALL=C sort -k6) > "$OUT/boot-tree.txt"
# и содержимое: манифест только с размерами пропустил неверный PARTUUID в extlinux.conf (одинаковая длина)
(cd /build/rootfs && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) > "$OUT/rootfs-sha256.txt"
(cd /build/boot && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) > "$OUT/boot-sha256.txt"
find /build/rootfs ! -type d ! -type f ! -type l | sed 's/^/   особый файл: /'

echo "== 7. файловые системы (без монтирования)"
if [ "$MODE" = f2fs ]; then
    rm -f "$OUT/rootfs.f2fs" "$OUT/boot.ext4"
    truncate -s "${ROOT_MIB}M" "$OUT/rootfs.f2fs"      # ровно размер раздела 2: 5631 МиБ
    mkfs.f2fs -f -l "$ROOT_LABEL" -U "$ROOT_UUID" "$OUT/rootfs.f2fs" $((ROOT_MIB * 2048)) | grep -E 'Info: (Label|total sectors|Overprovision)|Error|format' | sed 's/^/     /'
    [ "$(stat -c %s "$OUT/rootfs.f2fs")" -eq $((ROOT_MIB * 1048576)) ]
    sload.f2fs -P -f /build/rootfs "$OUT/rootfs.f2fs"
    fsck.f2fs --dry-run -f "$OUT/rootfs.f2fs" | grep -vE '\[Ok\.\]' | tail -15
    N_FS=$(fsck.f2fs --dry-run -t "$OUT/rootfs.f2fs" | grep -c -- '-- '); N_SRC=$(( $(find /build/rootfs | wc -l) - 1 ))
echo "   f2fs-образ: записей в дереве образа $N_FS, в каталоге-источнике $N_SRC"; [ "$N_FS" = "$N_SRC" ] || { echo "!! число записей не совпадает"; exit 5; }
    mke2fs -q -t ext4 -L "$BOOT_LABEL" -U "$BOOT_UUID" -d /build/boot -F "$OUT/boot.ext4" "${BOOT_MIB}m"
    e2fsck -fn "$OUT/boot.ext4"
    dumpe2fs -h "$OUT/boot.ext4" 2>/dev/null | grep -E 'Filesystem (features|UUID|state)|Block count|Free blocks|Block size'
else
    rm -f "$OUT/rootfs.ext4"
    mke2fs -q -t ext4 -L "$ROOT_LABEL" -U "$ROOT_UUID" -d /build/rootfs -F "$OUT/rootfs.ext4" "${ROOT_MIB}m"
    e2fsck -fn "$OUT/rootfs.ext4"
    dumpe2fs -h "$OUT/rootfs.ext4" 2>/dev/null | grep -E 'Filesystem (features|UUID|state)|Block count|Free blocks|Block size'
fi

install -m 0644 /build/ub/usr/lib/u-boot/pyra/MLO /build/ub/usr/lib/u-boot/pyra/u-boot.img "$OUT/"
cp "$EXT" "$OUT/extlinux.conf"
(cd "$OUT" && find . -maxdepth 1 -type f \( -name MLO -o -name u-boot.img -o -name '*.f2fs' -o -name '*.ext4' \) | LC_ALL=C sort | xargs sha256sum > FS-SHA256SUMS; cat FS-SHA256SUMS)
chown -R "$HOST_UID:$HOST_GID" /w/out/build
echo "===== готово: $OUT"; ls -la "$OUT"
