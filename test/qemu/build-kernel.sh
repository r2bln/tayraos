#!/bin/bash
# Собрать в контейнере два тестовых ядра linux-5.6.19 (vanilla) для qemu-system-arm -M virt, Cortex-A15.
#   k1: командная строка как у ядра Pyra 5.6.19-daveiii-pyradef-aufs —
#       CONFIG_CMDLINE="coherent_pool=1M twl4030_charger.allow_usb=1 fsck.repair=yes rootfstype=f2fs  rootwait ignore_loglevel"
#       + CONFIG_CMDLINE_EXTEND=y (дописывается к строке загрузчика);
#   k2: как у 5.6.19-pyradef — CONFIG_CMDLINE="coherent_pool=1M twl4030_charger.allow_usb=1" + CMDLINE_FROM_BOOTLOADER.
# Остальные параметры сведены к конфигам ядер Pyra там, где это важно для загрузки (no eBPF syscall,
# no CHECKPOINT_RESTORE, legacy uevent helper). Ничего с хоста не запускается: только исходники kernel.org.
set -euo pipefail

SRC=/w/downloads/kernel/linux-5.6.19.tar.xz
OUT=/w/out/qemu
JOBS=$(nproc)
mkdir -p "$OUT"

echo "== проверка sha256 исходника"
echo "62532fb257fe98a68601e4ca36bd3d34300b4f26f447bf495df4693442601ee8  $SRC" | sha256sum -c -

if [ ! -d /build/linux-5.6.19 ]; then
    echo "== распаковка"
    tar -xJf "$SRC" -C /build
fi
cd /build/linux-5.6.19

# Обёртка над кросс-gcc. Debian cross gcc 12 по умолчанию -march=armv7-a+fp -mfloat-abi=hard,
# поэтому проверка cc-option(-march=armv7-a) в arch/arm/Makefile проваливается и ядро берёт
# запасной -march=armv5t, который gcc 12 не собирает. Ядро всё равно компилируется с soft-float
# (-msoft-float), так что обёртка лишь делает это раньше. Исходники ядра не правятся.
mkdir -p /build/xbin
cat > /build/xbin/arm-linux-gnueabihf-gcc <<'WRAP'
#!/bin/sh
exec /usr/bin/arm-linux-gnueabihf-gcc -mfloat-abi=soft -mfpu=vfp "$@"
WRAP
chmod +x /build/xbin/arm-linux-gnueabihf-gcc
export PATH=/build/xbin:$PATH
export ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-

common_opts=(
    --enable VIRTIO --enable VIRTIO_MMIO --enable VIRTIO_BLK --enable VIRTIO_NET
    --enable SECURITY --enable EXT4_FS --enable EXT4_FS_SECURITY --enable EXT4_FS_POSIX_ACL \
    --enable F2FS_FS --enable F2FS_FS_XATTR --enable F2FS_FS_POSIX_ACL --enable F2FS_FS_SECURITY
    --disable BPF_SYSCALL --disable CGROUP_BPF --disable CHECKPOINT_RESTORE
    --enable UEVENT_HELPER --set-str UEVENT_HELPER_PATH "/sbin/hotplug" --enable FW_LOADER_USER_HELPER
    --enable SECCOMP --enable SECCOMP_FILTER --enable USER_NS --enable NET_NS
    --enable AUTOFS_FS --enable NET_SCH_FQ_CODEL --enable NET_SCHED
    --enable CGROUPS --enable CGROUP_SCHED --enable CFS_BANDWIDTH --enable CGROUP_PIDS
    --enable CGROUP_FREEZER --enable CGROUP_DEVICE --enable CPUSETS --enable MEMCG --enable CGROUP_CPUACCT
    --enable PSI --enable DEVTMPFS --enable DEVTMPFS_MOUNT
    --enable SERIAL_AMBA_PL011 --enable SERIAL_AMBA_PL011_CONSOLE
    --disable MODULE_SIG --disable SYSTEM_TRUSTED_KEYRING --set-str SYSTEM_TRUSTED_KEYS ""
    --disable DEBUG_INFO --disable LOCALVERSION_AUTO --disable COMPILE_TEST
)

build_variant() {   # $1 = имя, $2.. = опции командной строки для scripts/config
    local name=$1; shift
    local obj=/build/obj-$name
    echo "== конфигурация: $name"
    make O="$obj" multi_v7_defconfig >/dev/null
    ./scripts/config --file "$obj/.config" "${common_opts[@]}" "$@" \
        --set-str LOCALVERSION "-qemu-$name"
    make O="$obj" olddefconfig </dev/null >/dev/null
    echo "   CMDLINE:            $(grep -E '^CONFIG_CMDLINE=' "$obj/.config")"
    echo "   CMDLINE_EXTEND:     $(grep -E '^CONFIG_CMDLINE_EXTEND=' "$obj/.config" || echo n)"
    echo "   CMDLINE_FROM_BL:    $(grep -E '^CONFIG_CMDLINE_FROM_BOOTLOADER=' "$obj/.config" || echo n)"
    grep -E '^CONFIG_(VIRTIO|VIRTIO_MMIO|VIRTIO_BLK|VIRTIO_NET|SECURITY|EXT4_FS[A-Z_]*|F2FS_FS[A-Z_]*|BPF_SYSCALL|CHECKPOINT_RESTORE|UEVENT_HELPER|UEVENT_HELPER_PATH|ARM_LPAE|ARCH_VIRT|SMP|NR_CPUS|PREEMPT)=' "$obj/.config" | sed 's/^/   /'
    echo "== сборка: $name (-j$JOBS)"
    # Debian cross gcc 12 по умолчанию armv7-a+fp/hard: без soft-float проверка cc-option для
    # -march=armv7-a проваливается, и ядро уходит на -march=armv5t, который новый gcc не собирает.
    make O="$obj" V=1 arch/arm/kernel/traps.o 2>&1 | grep -E "armv5t|armv7-a" | sed 's/^/   флаги: /' | cut -c1-400
    make O="$obj" -j"$JOBS" zImage > "/build/build-$name.log" 2>&1 || {
        echo "!! сборка не удалась, конец журнала:"; tail -40 "/build/build-$name.log"; exit 1; }
    tail -3 "/build/build-$name.log"
    cp "$obj/arch/arm/boot/zImage" "$OUT/zImage-5.6.19-$name"
    cp "$obj/.config" "$OUT/config-5.6.19-$name"
    "$obj/scripts/extract-ikconfig" "$OUT/zImage-5.6.19-$name" 2>/dev/null | grep -E '^CONFIG_CMDLINE' > "$OUT/ikconfig-cmdline-$name.txt" || true
    cat "$OUT/ikconfig-cmdline-$name.txt" | sed 's/^/   в образе: /'
    sha256sum "$OUT/zImage-5.6.19-$name"
}

build_variant k1 --set-str CMDLINE "coherent_pool=1M twl4030_charger.allow_usb=1 fsck.repair=yes rootfstype=f2fs  rootwait ignore_loglevel" \
                 --enable CMDLINE_EXTEND --disable CMDLINE_FORCE --disable CMDLINE_FROM_BOOTLOADER
build_variant k2 --set-str CMDLINE "coherent_pool=1M twl4030_charger.allow_usb=1" \
                 --disable CMDLINE_EXTEND --disable CMDLINE_FORCE --enable CMDLINE_FROM_BOOTLOADER

echo "== готово"
ls -la "$OUT"
chown -R "${HOST_UID:-1000}:${HOST_GID:-1000}" "$OUT" 2>/dev/null || true
