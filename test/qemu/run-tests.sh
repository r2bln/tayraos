#!/bin/bash
# Boot the finished disk images in QEMU and run the checks (inside the tayraos-build container):
#   make test            — everything; or   docker run --rm -v "$PWD:/w" tayraos-build bash /w/test/qemu/run-tests.sh t1 t2
# Строка ядра для каждого теста берётся из НАСТОЯЩЕГО extlinux.conf образа; меняется только имя консоли
# (ttyO2 → ttyAMA0, у virt-платы PL011) и добавляется systemd.mask=serial-getty@ttyO2.service
# (устройства ttyO2 в QEMU нет). Образ подключается снимком и не изменяется.
set -u
. /w/build/env.sh
K1=5.6.19-daveiii-pyradef-aufs; K2=5.6.19-pyradef
DTB=omap5-letux-cortex15-v5.3+pyra-v5.3.dtb
D1=/w/downloads/deb/linux-image-5.6.19-daveiii-pyradef-aufs_5.6.19-daveiii-pyradef-aufs-5_armhf.deb
D2=/w/downloads/deb/linux-image-5.6.19-pyradef_5.6.19-pyradef-10_armhf.deb
OUT=/w/out/qemu/results; mkdir -p "$OUT"
trap 'chown -R "${HOST_UID:-1000}:${HOST_GID:-1000}" /w/out 2>/dev/null' EXIT
RES="$OUT/results.jsonl"; : > "$RES"

h() { dpkg-deb --fsys-tarfile "$1" | tar -xO "$2" | sha256sum | cut -d' ' -f1; }
{
    echo "$(h $D1 ./boot/vmlinuz-$K1)  vmlinuz-$K1"
    echo "$(h $D2 ./boot/vmlinuz-$K2)  vmlinuz-$K2"
    echo "$(h $D1 ./usr/lib/linux-image-$K1/$DTB)  dtb-daveiii/$DTB"
    echo "$(h $D2 ./usr/lib/linux-image-$K2/$DTB)  dtb-pyradef/$DTB"
} > /w/out/qemu/kernel-file-sha256.txt

append_for() {   # $1 = extlinux.conf, $2 = label → значение append
    awk -v L="label $2" '$0 == L {f = 1; next} /^label / {f = 0} f && $1 == "append" {sub(/^ *append +/, ""); print}' "$1"
}
to_qemu() { echo "$1" | sed "s/console=ttyO2,115200n8/console=ttyAMA0,115200n8/"; }

F2FS_ARGS="--root-fstype f2fs --boot-fstype ext4 --partuuids $DISK_ID-01,$DISK_ID-02 --uuid $UUID --caps-service tayraos-caps.service"
EXT4_ARGS="--root-fstype ext4 --partuuids $DISK_ID_EXT4-01 --uuid $UUID_EXT4"
KERNELS="$K1,$K2"
MASK="systemd.mask=serial-getty@ttyO2.service"

A_F2FS_1="$(to_qemu "$(append_for /w/out/build/f2fs/extlinux.conf daveiii)")"
A_F2FS_2="$(to_qemu "$(append_for /w/out/build/f2fs/extlinux.conf pyradef)")"
A_EXT4_1="$(to_qemu "$(append_for /w/out/build/ext4/extlinux.conf daveiii)")"
A_EXT4_2="$(to_qemu "$(append_for /w/out/build/ext4/extlinux.conf pyradef)")"

run() {   # имя, ожидаемый результат, остальные аргументы test-boot.py
    local name=$1 want=$2; shift 2
    echo "================ $name"
    python3 /w/test/qemu/test-boot.py --name "$name" --log "$OUT/$name.log" "$@" > "$OUT/$name.out" 2>&1
    local rc=$?
    { grep -E '^   \[' "$OUT/$name.out"; tail -1 "$OUT/$name.out"; } | sed 's/^   /     /' | cut -c1-600
    local got=fail; [ $rc -eq 0 ] && got=pass
    tail -1 "$OUT/$name.out" >> "$RES"
    if [ "$got" = "$want" ]; then echo "     ИТОГ: $got (ожидалось $want) — OK"; return 0
    else echo "     ИТОГ: $got (ожидалось $want) — НЕСОВПАДЕНИЕ"; return 1; fi
}

# Локальное зеркало стенда: настоящие базы и пакет less (core) с официального зеркала, скачанные на хосте
# curl'ом in /w/test/qemu/mirror (см. SHA256SUMS там же); отдаются гостю через http на 10.0.2.2:8000.
# Подписи — настоящие, так что проверка ключей ключницей образа выполняется как есть.
MIR=/w/test/qemu/mirror
(cd "$MIR" && sha256sum -c --strict SHA256SUMS | sed 's/^/   /') || { echo "!! файлы локального зеркала не прошли проверку сумм"; exit 9; }
echo "локальное зеркало: $(find "$MIR" -type f | wc -l) файлов, $(du -sh "$MIR" | cut -f1)"
python3 -m http.server 8000 --directory "$MIR" --bind 0.0.0.0 > /tmp/http.log 2>&1 &
HTTP_PID=$!
sleep 2
python3 - <<'PYCHK' || { echo "локальное зеркало не отвечает"; exit 9; }
import urllib.request
assert len(urllib.request.urlopen("http://127.0.0.1:8000/armv7h/core/core.db", timeout=10).read()) > 200000
PYCHK
MIRROR_ARGS="--mirror-url http://10.0.2.2:8000"

ONLY="$*"
want() { [ -z "$ONLY" ] || echo " $ONLY " | grep -q " $1 "; }

FAIL=0
want t1 && { run t1-f2fs-k1 pass --kernel /w/out/qemu/zImage-5.6.19-k1 --disk "$IMG_F2FS" --append "$A_F2FS_1 $MASK" \
        --release 5.6.19-qemu-k1 --kernels "$KERNELS" $F2FS_ARGS $MIRROR_ARGS --expect-cmdline "root=PARTUUID=$DISK_ID-02,rootfstype=f2fs,ignore_loglevel" || FAIL=1; }
want t2 && { run t2-f2fs-k2 pass --kernel /w/out/qemu/zImage-5.6.19-k2 --disk "$IMG_F2FS" --append "$A_F2FS_2 $MASK" \
        --release 5.6.19-qemu-k2 --kernels "$KERNELS" $F2FS_ARGS $MIRROR_ARGS --expect-cmdline "root=PARTUUID=$DISK_ID-02,coherent_pool=1M" || FAIL=1; }
# systemd.mask= должен стоять ДО «--» (иначе он уйдёт аргументом в init, как и зашитая строка ядра)
A_EXT4_1_MASKED="$(echo "$A_EXT4_1" | sed "s/ --$/ $MASK --/")"
want t3 && { run t3-ext4-k1-dashes pass --kernel /w/out/qemu/zImage-5.6.19-k1 --disk "$IMG_EXT4" --append "$A_EXT4_1_MASKED" \
        --release 5.6.19-qemu-k1 --kernels "$KERNELS" $EXT4_ARGS $MIRROR_ARGS --expect-cmdline "root=PARTUUID=$DISK_ID_EXT4-01, -- coherent_pool=1M twl4030_charger.allow_usb=1 fsck.repair=yes rootfstype=f2fs" || FAIL=1; }
want t4 && { run t4-ext4-k2 pass --kernel /w/out/qemu/zImage-5.6.19-k2 --disk "$IMG_EXT4" --append "$A_EXT4_2 $MASK" \
        --release 5.6.19-qemu-k2 --kernels "$KERNELS" $EXT4_ARGS $MIRROR_ARGS --expect-cmdline "root=PARTUUID=$DISK_ID_EXT4-01,coherent_pool=1M" || FAIL=1; }
# негативные контроли: они должны провалиться именно так, как предсказывает анализ
want t5 && { run t5-ext4-k1-no-dashes pass --kernel /w/out/qemu/zImage-5.6.19-k1 --disk "$IMG_EXT4" \
        --append "$(echo "$A_EXT4_1" | sed 's/ coherent_pool=1M --$//') $MASK" --no-network --timeout 300 \
        --expect "VFS: Unable to mount root fs" || FAIL=1; }
want t6 && { run t6-f2fs-k1-root-uuid pass --kernel /w/out/qemu/zImage-5.6.19-k1 --disk "$IMG_F2FS" \
        --append "$(echo "$A_F2FS_1" | sed "s|root=PARTUUID=$DISK_ID-02|root=UUID=$UUID|") $MASK" --no-network --timeout 240 \
        --expect "Waiting for root device" || FAIL=1; }
want t7 && { run t7-f2fs-k1-swap-partuuid pass --kernel /w/out/qemu/zImage-5.6.19-k1 --disk "$IMG_F2FS" \
        --append "$(echo "$A_F2FS_1" | sed "s|root=PARTUUID=$DISK_ID-02|root=PARTUUID=$DISK_ID-01|") $MASK" --no-network --timeout 300 \
        --expect "VFS: Unable to mount root fs" || FAIL=1; }

echo "================ сводка"
while IFS= read -r line; do echo "$line" | python3 -c '
import json, sys
r = json.loads(sys.stdin.read())
bad = [c for c in r["checks"] if not c["ok"]]
print("  %-28s %s  %4d с  проверок %d, провалов %d %s" % (r["test"], "PASS" if r["ok"] else "FAIL", r["seconds"], len(r["checks"]), len(bad), ("| " + bad[0]["name"] + ": " + bad[0]["detail"][:160]) if bad else ""))
'; done < "$RES"
kill $HTTP_PID 2>/dev/null
chown -R "${HOST_UID:-1000}:${HOST_GID:-1000}" "$OUT" 2>/dev/null
echo "FAIL=$FAIL"
exit $FAIL
