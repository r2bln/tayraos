#!/bin/bash
# Запись образа на SD-карту. Запускает пользователь:
#     sudo build/write-card.sh /dev/sdX            # main image (partition 1 ext4 /boot, partition 2 f2fs /)
#     sudo build/write-card.sh /dev/sdX ext4       # backup image (single ext4 partition)
#
# Устройство проверяется по свойствам (диск, TRAN=usb, модель — если задана CARD_MODEL, объём больше образа,
# ничего не смонтировано, имя не nvme*, не системный диск) — а не по букве.
# The card model check is opt-in: set CARD_MODEL (see lsblk -do MODEL) to require an exact model.
# Nothing is mounted, no partition is resized. Log: out/write-card.log
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
. "$HERE/env.sh"
LOG="$HERE/../out/write-card.log"
mkdir -p "$(dirname "$LOG")"
exec > >(tee -a "$LOG") 2>&1

say() { echo "[$(date '+%F %T')] $*"; }
die() { say "ОТКАЗ: $*"; echo; echo "!!! ОТКАЗ: $*"; exit 1; }

DEV="${1:-}"
KIND="${2:-f2fs}"
case "$KIND" in
    f2fs) IMG="$IMG_F2FS" ;;
    ext4) IMG="$IMG_EXT4" ;;
    *) die "второй аргумент: f2fs или ext4 (получено «$KIND»)" ;;
esac
[ -n "$DEV" ] || die "укажите устройство, например: sudo build/$0 /dev/sdX [f2fs|ext4]"
[ "$(id -u)" -eq 0 ] || die "нужен sudo"
[ -f "$IMG" ] || die "образ не найден: $IMG"
[ -f "$IMG.sha256" ] || die "нет файла суммы: $IMG.sha256"

say "================ запись $IMG на $DEV"
say "образ: $(stat -c '%s байт, изменён %y' "$IMG")"
say "ожидаемый sha256: $(cut -d' ' -f1 "$IMG.sha256")"

say "== 1. какое устройство подано"
DEV="$(readlink -f "$DEV")"
NAME="$(basename "$DEV")"
[ -b "$DEV" ] || die "$DEV — не блочное устройство"
[ -e "/sys/class/block/$NAME" ] || die "$DEV не найдено в /sys/class/block"
[ ! -e "/sys/class/block/$NAME/partition" ] || die "$DEV — раздел, а не диск целиком"
case "$NAME" in nvme*) die "nvme* не трогаем" ;; esac
ROOTSRC="$(findmnt -no SOURCE /)"
ROOTDISK="$(lsblk -npo PKNAME "$ROOTSRC" 2>/dev/null | head -1)"
[ -n "$ROOTDISK" ] || ROOTDISK="$ROOTSRC"
[ "$DEV" != "$ROOTDISK" ] || die "$DEV — диск с корневой файловой системой"
TRAN="$(lsblk -dno TRAN "$DEV" | tr -d ' ')"
MODEL="$(lsblk -dno MODEL "$DEV" | sed 's/^ *//; s/ *$//')"
VENDOR="$(lsblk -dno VENDOR "$DEV" | sed 's/^ *//; s/ *$//')"
SIZE="$(lsblk -bdno SIZE "$DEV" | head -1 | tr -d " ")"      # в байтах; lsblk -b и для нерабочих LUN даёт честный 0
SERIAL="$(udevadm info -q property -n "$DEV" | sed -n 's/^ID_SERIAL=//p')"
say "    устройство: /dev/$NAME  TRAN=$TRAN  модель=«$MODEL»  производитель=«$VENDOR»"
say "    съёмный=$(cat "/sys/block/$NAME/removable")  объём=$SIZE байт ($((SIZE / 1000000000)) ГБ)  ID_SERIAL=$SERIAL"
[ "$TRAN" = "usb" ] || die "TRAN=$TRAN, а не usb — это не карта в USB-ридере"
[ -z "${CARD_MODEL:-}" ] || [ "$MODEL" = "$CARD_MODEL" ] || die "модель «$MODEL», а не «$CARD_MODEL»"
[ "$SIZE" -gt "$(stat -c %s "$IMG")" ] || die "объём $SIZE байт меньше образа"

say "== 2. ничего не смонтировано и не занято"
lsblk -npo NAME,TYPE,FSTYPE,LABEL,MOUNTPOINTS "$DEV" | sed 's/^/    /'
if lsblk -nro NAME,MOUNTPOINTS "$DEV" | awk 'NF > 1 {exit 0} END {exit 1}'; then
    die "на $DEV или его разделах есть смонтированные файловые системы"
fi
if lsblk -nro TYPE "$DEV" | grep -qxE 'crypt|lvm|raid|mpath|dmraid'; then
    die "у $DEV есть потомки crypt/lvm/raid — не трогаем"
fi
if grep -qsE "^/dev/${NAME}([0-9]+)? " /proc/swaps; then die "$DEV используется как swap"; fi

say "== 3. контрольная сумма образа перед записью"
( cd "$(dirname "$IMG")" && sha256sum -c --strict "$(basename "$IMG").sha256" ) | sed 's/^/    /'

say "== 4. запись (bs=4M conv=fsync)"
T0=$SECONDS
dd if="$IMG" of="$DEV" bs=4M conv=fsync status=progress
say "    записано за $((SECONDS - T0)) с"

say "== 5. обратное чтение с карты в обход кэша и сверка sha256"
sync
WANT="$(cut -d' ' -f1 "$IMG.sha256")"
NBLK=$((IMG_SIZE / 4194304))
# Читаем именно с карты, а не из страничного кэша. GNU dd здесь называется gnudd: /usr/bin/dd в этой
# системе — uutils (Rust), его iflag=direct на блочном устройстве вернул EINVAL (29.11.2026).
MODE="gnudd + iflag=direct"
set +e
GOT="$(gnudd if="$DEV" iflag=direct bs=4M count=$NBLK status=none 2>/tmp/write-card.dd.err | sha256sum | cut -d' ' -f1)"
RC=$?
set -e
if [ "$RC" -ne 0 ] || [ "${#GOT}" -ne 64 ]; then
    say "    прямое чтение не получилось (rc=$RC: $(tr -s ' \n' ' ' < /tmp/write-card.dd.err)); читаю обычно после сброса кэша устройства"
    MODE="сброс кэша (blockdev --flushbufs) + gnudd"
    blockdev --flushbufs "$DEV"
    set +e
    GOT="$(gnudd if="$DEV" bs=4M count=$NBLK status=none 2>/tmp/write-card.dd.err | sha256sum | cut -d' ' -f1)"
    RC=$?
    set -e
fi
rm -f /tmp/write-card.dd.err
[ "$RC" -eq 0 ] && [ "${#GOT}" -eq 64 ] || die "чтение с карты завершилось с ошибкой (rc=$RC) — сверки не было"
say "    способ: $MODE"
say "    образ:   $WANT"
say "    с карты: $GOT"
if [ "$GOT" = "$WANT" ]; then
    say "    СОВПАДАЕТ"
else
    say "    РАСХОЖДЕНИЕ"
    echo
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "!!! sha256 записанного НЕ СОВПАЛ с образом. Картой пользоваться нельзя."
    echo "!!! Проверьте карту и ридер и запишите заново."
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    partprobe "$DEV" 2>/dev/null || true
    exit 2
fi

say "== 6. перечитывание таблицы разделов"
partprobe "$DEV"
udevadm settle
lsblk -o NAME,SIZE,FSTYPE,LABEL "$DEV" | sed 's/^/    /'
say "================ ГОТОВО: образ записан и сверён"
echo
echo "Образ «$(basename "$IMG")» записан на /dev/$NAME и сверен по sha256. Карта не монтировалась и не расширялась."
