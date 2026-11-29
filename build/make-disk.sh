#!/bin/bash
# Собрать образ диска на хосте БЕЗ root: sfdisk (MBR с фиксированным id), разделы и сырой загрузчик dd-ом,
# затем проверить таблицу и побайтовое совпадение всех областей с исходниками, посчитать sha256.
# usage: build/make-disk.sh f2fs|ext4   (after build/build-rootfs.sh in the container)
set -euo pipefail
MODE="${1:?usage: make-disk.sh f2fs|ext4}"
. "$(dirname "${BASH_SOURCE[0]}")/env.sh"
SRC="$BUILD_OUT/$MODE"
case "$MODE" in
    f2fs) IMG="$IMG_F2FS"; DID="$DISK_ID"; PARTS=(boot.ext4 rootfs.f2fs); SEEKS=(1 513) ;;
    ext4) IMG="$IMG_EXT4";   DID="$DISK_ID_EXT4"; PARTS=(rootfs.ext4); SEEKS=(1) ;;
    *) echo "MODE=f2fs|ext4" >&2; exit 2 ;;
esac
[ -e "$IMG" ] && { echo "образ уже существует: $IMG (удалите, чтобы пересобрать)" >&2; exit 3; }
(cd "$SRC" && sed 's|  \./|  |' FS-SHA256SUMS | sha256sum -c --strict -)

echo "== 1. файл образа ровно 6144 МиБ"
truncate -s 6144M "$IMG"
[ "$(stat -c %s "$IMG")" -eq "$IMG_SIZE" ]

echo "== 2. таблица разделов (MBR, id диска 0x$DID)"
if [ "$MODE" = f2fs ]; then
    sfdisk -q "$IMG" <<SFD
label: dos
label-id: 0x$DID
unit: sectors
start=2048, size=$((BOOT_MIB * 2048)), type=83, bootable
start=$((2048 + BOOT_MIB * 2048)), type=83
SFD
else
    sfdisk -q "$IMG" <<SFD
label: dos
label-id: 0x$DID
unit: sectors
start=2048, type=83, bootable
SFD
fi

echo "== 3. запись разделов и загрузчика"
for i in "${!PARTS[@]}"; do
    dd if="$SRC/${PARTS[$i]}" of="$IMG" bs=1M seek="${SEEKS[$i]}" conv=notrunc status=none
done
dd if="$SRC/MLO"        of="$IMG" bs=128K seek=1 count=1 conv=notrunc status=none
dd if="$SRC/u-boot.img" of="$IMG" bs=384K seek=1 count=1 conv=notrunc status=none

echo "== 4. проверки"
sfdisk -d "$IMG" | tee "$SRC/sfdisk-dump.txt"
echo "-- сигнатура 55AA и id диска: $(xxd -s 440 -l 4 -p "$IMG") / $(xxd -s 510 -l 2 -p "$IMG")"
[ "$(xxd -s 440 -l 4 -p "$IMG")" = "$DID" ] && [ "$(xxd -s 510 -l 2 -p "$IMG")" = "55aa" ]
MLO_SZ=$(stat -c %s "$SRC/MLO"); UB_SZ=$(stat -c %s "$SRC/u-boot.img")
cmp -n "$MLO_SZ" "$SRC/MLO" <(dd if="$IMG" bs=128K skip=1 count=1 status=none) && echo "-- MLO: побайтово совпадает ($MLO_SZ Б)"
cmp -n "$UB_SZ" "$SRC/u-boot.img" <(dd if="$IMG" bs=384K skip=1 count=1 status=none) && echo "-- u-boot.img: побайтово совпадает ($UB_SZ Б)"
for i in "${!PARTS[@]}"; do
    SZ_MIB=$(( $(stat -c %s "$SRC/${PARTS[$i]}") / 1048576 ))
    cmp "$SRC/${PARTS[$i]}" <(dd if="$IMG" bs=1M skip="${SEEKS[$i]}" count="$SZ_MIB" status=none) && echo "-- раздел $((i + 1)) (${PARTS[$i]}, $SZ_MIB МиБ): побайтово совпадает"
done
# между загрузчиком и первым разделом и внутри области загрузчика всё остальное — нули
echo "-- нули в 0..128К: $(dd if="$IMG" bs=128K skip=0 count=1 status=none | tr -d '\0' | wc -c) Б не-ноль; в 714К..1М: $(dd if="$IMG" bs=1K skip=714 count=310 status=none | tr -d '\0' | wc -c) Б не-ноль"
echo "== 5. sha256"
(cd "$(dirname "$IMG")" && sha256sum "$(basename "$IMG")" | tee "$(basename "$IMG").sha256")
chown "${HOST_UID:-1000}:${HOST_GID:-1000}" "$IMG" "$IMG.sha256" "$SRC" 2>/dev/null || true
ls -la "$IMG"
