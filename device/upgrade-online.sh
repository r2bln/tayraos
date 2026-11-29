#!/bin/bash
# Pyra, 29.11.2026 (утро): обновление до текущих репозиториев Arch ARM + Xorg и XFCE.
# Пакеты идут по Wi-Fi из локального зеркала (REPO_URL; на хосте сборки — python3 -m http.server в каталоге
# собранного репозитория): это те же 376 пакетов,
# что прошли репетицию в chroot, с проверенными подписями. systemd закреплён (IgnorePkg): ядро 5.6 не
# умеет того, что требует systemd >= 260. systemd 257 слинкован с OpenSSL 3, репозиторий — с OpenSSL 4:
# поэтому до транзакции ставится openssl3-compat, а после — возвращается (обновление openssl удаляет .so.3).
# Запуск:   nohup setsid bash /root/upgrade-online.sh > /root/upgrade.log 2>&1 &
set -u
: "${REPO_URL:?базовый адрес локального зеркала, например http://192.168.1.10:8000/armv7h}"
C=/etc/pacman-local.conf          # копия /etc/pacman.conf с Server = $REPO_URL/$repo
COMPAT=/var/cache/pacman/pkg/openssl3-compat-3.4.0-1-armv7h.pkg.tar.zst
TARGETS="$(tr '\n' ' ' < /root/targets.txt)"
sed "s|^Include = /etc/pacman.d/mirrorlist|Server = $REPO_URL/\$repo|" /etc/pacman.conf > "$C"
echo "== 0. $(date '+%F %T') время UTC $(date -u '+%F %T'); сеть: $(ip -4 -o addr show wlan0 | cut -d' ' -f7)"
echo "== 1. базы репозитория с $REPO_URL"
pacman --config "$C" -Syy --noconfirm || exit 2
echo "== 2. openssl3-compat (systemd 257 остаётся слинкован с OpenSSL 3)"
pacman -U --noconfirm --overwrite 'usr/lib/libssl.so.3' --overwrite 'usr/lib/libcrypto.so.3' "$COMPAT" || exit 3
echo "== 3. план транзакции — сверить с планом, полученным на хосте"
pacman --config "$C" -Sup --print-format '%n %v' $TARGETS > /root/upgrade-plan.txt 2>/root/upgrade-plan.err
echo "   план с устройства: $(grep -c . /root/upgrade-plan.txt) пакетов; на хосте: $(grep -c . /root/upgrade-plan.host)"
if diff <(sort /root/upgrade-plan.txt) <(sort /root/upgrade-plan.host) > /root/upgrade-plan.diff; then echo "   совпадает"; else echo "   !! ОТЛИЧАЕТСЯ:"; head -20 /root/upgrade-plan.diff; fi
echo "== 4. $(date '+%F %T') транзакция: обновление всего + Xorg/XFCE"
pacman --config "$C" -Su --noconfirm $TARGETS; rc=$?
echo "   pacman -Su завершился с кодом $rc"
echo "== 5. вернуть файлы OpenSSL 3, которые удалило обновление openssl (нужны systemd 257, в том числе pam_systemd)"
if [ ! -e /usr/lib/libssl.so.3 ] || [ ! -e /usr/lib/libcrypto.so.3 ]; then
    pacman -R --noconfirm openssl3-compat 2>/dev/null
    pacman -U --noconfirm --overwrite 'usr/lib/libssl.so.3' --overwrite 'usr/lib/libcrypto.so.3' "$COMPAT"
fi
ls -la /usr/lib/libssl.so.3 /usr/lib/libcrypto.so.3
pacman -Qo /usr/lib/libssl.so.3 /usr/lib/libcrypto.so.3
ldd /usr/lib/systemd/systemd-resolved | grep -E "libssl|libcrypto|not found" | head -4
echo "== 6. итог $(date '+%F %T')"
pacman -Q systemd systemd-libs openssl openssl3-compat glibc pacman gcc-libs libgcc xorg-server xfce4-session lightdm networkmanager wpa_supplicant bluez openssh 2>&1
systemctl is-system-running
echo "UPGRADE-DONE rc=$rc"
