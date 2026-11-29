#!/bin/bash
# Проверка записанной карты — ТОЛЬКО ЧТЕНИЕ: ничего не записывает, не монтирует, разделы не трогает.
#     sudo build/verify-card.sh /dev/sdX            # карта с основным образом
#     sudo build/verify-card.sh /dev/sdX ext4       # карта с запасным образом
#
# Читает с карты ровно столько байт, сколько в образе, в обход страничного кэша (O_DIRECT), и сверяет sha256
# с образом. GNU dd здесь называется gnudd: /usr/bin/dd в этой системе — uutils (Rust), его iflag=direct
# на блочном устройстве вернул EINVAL. Если прямое чтение недоступно — сбрасывает кэш устройства и читает обычно.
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
    f2fs) IMG="$IMG_F2FS"; P1=50595241-01; P2=50595241-02; L1=PYRABOOT; L2=PYRAARCH ;;
    ext4) IMG="$IMG_EXT4";   P1=50595242-01; P2="";           L1=PYRAEXT4; L2="" ;;
    *) die "второй аргумент: f2fs или ext4 (получено «$KIND»)" ;;
esac
[ -n "$DEV" ] || die "укажите устройство, например: sudo build/verify-card.sh /dev/sdX [f2fs|ext4]"
[ "$(id -u)" -eq 0 ] || die "нужен sudo"
[ -f "$IMG" ] && [ -f "$IMG.sha256" ] || die "нет образа или файла суммы: $IMG"

say "================ проверка карты $DEV против $IMG (только чтение)"
DEV="$(readlink -f "$DEV")"
NAME="$(basename "$DEV")"
[ -b "$DEV" ] || die "$DEV — не блочное устройство"
[ -e "/sys/class/block/$NAME" ] && [ ! -e "/sys/class/block/$NAME/partition" ] || die "$DEV — не диск целиком"
case "$NAME" in nvme*) die "nvme* не трогаем" ;; esac
ROOTSRC="$(findmnt -no SOURCE /)"
ROOTDISK="$(lsblk -npo PKNAME "$ROOTSRC" 2>/dev/null | head -1)"; [ -n "$ROOTDISK" ] || ROOTDISK="$ROOTSRC"
[ "$DEV" != "$ROOTDISK" ] || die "$DEV — диск с корневой файловой системой"
TRAN="$(lsblk -dno TRAN "$DEV" | tr -d ' ')"; MODEL="$(lsblk -dno MODEL "$DEV" | sed 's/^ *//; s/ *$//')"
SIZE="$(lsblk -bdno SIZE "$DEV" | head -1 | tr -d ' ')"
say "    устройство: /dev/$NAME  TRAN=$TRAN  модель=«$MODEL»  объём=$SIZE байт  ID_SERIAL=$(udevadm info -q property -n "$DEV" | sed -n 's/^ID_SERIAL=//p')"
[ "$TRAN" = "usb" ] || die "это не карта в USB-ридере (TRAN=$TRAN)"
[ -z "${CARD_MODEL:-}" ] || [ "$MODEL" = "$CARD_MODEL" ] || die "модель «$MODEL», а не «$CARD_MODEL»"
[ "$SIZE" -ge "$(stat -c %s "$IMG")" ] || die "объём $SIZE байт меньше образа"
if lsblk -nro NAME,MOUNTPOINTS "$DEV" | awk 'NF > 1 {exit 0} END {exit 1}'; then
    die "разделы карты смонтированы — отмонтируйте их перед проверкой: $(lsblk -nro NAME,MOUNTPOINTS "$DEV" | awk 'NF > 1' | tr -s ' ' | tr '\n' ';')"
fi

say "== 1. sha256 образа"
( cd "$(dirname "$IMG")" && sha256sum -c --strict "$(basename "$IMG").sha256" ) | sed 's/^/    /'
WANT="$(cut -d' ' -f1 "$IMG.sha256")"
NBLK=$((IMG_SIZE / 4194304))

say "== 2. чтение с карты в обход кэша ($NBLK блоков по 4 МиБ)"
MODE="gnudd + iflag=direct"
set +e
GOT="$(gnudd if="$DEV" iflag=direct bs=4M count=$NBLK status=none 2>/tmp/verify-card.dd.err | sha256sum | cut -d' ' -f1)"
RC=$?
set -e
if [ "$RC" -ne 0 ] || [ -z "$GOT" ] || [ "${#GOT}" -ne 64 ]; then
    say "    прямое чтение не получилось (rc=$RC: $(tr -s ' \n' ' ' < /tmp/verify-card.dd.err)), читаю обычно после сброса кэша устройства"
    MODE="сброс кэша (blockdev --flushbufs) + gnudd"
    blockdev --flushbufs "$DEV"
    set +e
    GOT="$(gnudd if="$DEV" bs=4M count=$NBLK status=none 2>/tmp/verify-card.dd.err | sha256sum | cut -d' ' -f1)"
    RC=$?
    set -e
fi
rm -f /tmp/verify-card.dd.err
[ "$RC" -eq 0 ] && [ "${#GOT}" -eq 64 ] || die "чтение с карты завершилось с ошибкой (rc=$RC)"
say "    способ: $MODE"
say "    образ:   $WANT"
say "    с карты: $GOT"
if [ "$GOT" != "$WANT" ]; then
    echo
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "!!! sha256 карты НЕ СОВПАЛ с образом. Картой пользоваться нельзя — запишите заново."
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS "$DEV"
    exit 2
fi
say "    СОВПАДАЕТ"

say "== 3. таблица разделов и файловые системы"
sfdisk -d "$DEV" | grep -E "^$DEV" | sed 's/^/    /'
lsblk -o NAME,SIZE,FSTYPE,LABEL,UUID,PARTUUID "$DEV" | sed 's/^/    /'
got_p1="$(lsblk -nro PARTUUID "/dev/${NAME}1" | head -1)"; got_l1="$(lsblk -nro LABEL "/dev/${NAME}1" | head -1)"
[ "$got_p1" = "$P1" ] && [ "$got_l1" = "$L1" ] || die "раздел 1 не такой, как в образе (PARTUUID=$got_p1, метка $got_l1)"
if [ -n "$P2" ]; then
    got_p2="$(lsblk -nro PARTUUID "/dev/${NAME}2" | head -1)"; got_l2="$(lsblk -nro LABEL "/dev/${NAME}2" | head -1)"
    [ "$got_p2" = "$P2" ] && [ "$got_l2" = "$L2" ] || die "раздел 2 не такой, как в образе (PARTUUID=$got_p2, метка $got_l2)"
fi
say "================ ГОТОВО: содержимое карты побайтово совпадает с образом"
echo
echo "Карта /dev/$NAME побайтово совпадает с образом «$(basename "$IMG")» (sha256 $WANT)."
