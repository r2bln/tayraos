#!/bin/bash
# Pyra, 29.11.2026: после обновления (Xorg, XFCE установлены) — настроить всё, кроме переключения
# сети на NetworkManager (это отдельно: net-switch.sh, потому что сеанс ssh идёт по этой же сети).
set -u
# Secrets come from a file outside any repository (see device/README.md).
. /root/tayraos.env
: "${WIFI_SSID:?}" "${WIFI_PSK:?}" "${USER_PASSWORD:?}"
echo "== 1. время и пояс"; timedatectl set-timezone Europe/Moscow; systemctl enable systemd-timesyncd.service
echo "== 2. X: драйвер fbdev (omapdrm с аппаратным поворотом TILER), тачскрин, раскладка Pyra"
install -Dm644 /root/pyra-xkb-symbols /usr/share/X11/xkb/symbols/pyra
cat > /etc/X11/xorg.conf.d/10-pyra.conf <<'X'
Section "Device"
        Identifier  "Pyra display"
        Driver      "fbdev"
        Option      "fbdev" "/dev/fb0"
EndSection

Section "InputClass"
        Identifier  "Pyra touchscreen"
        MatchProduct "TSC2007 Touchscreen"
        Option      "CalibrationMatrix" "0.998032 -0.004569 0.016723 -0.006564 1.083056 -0.031356 0 0 1"
EndSection

Section "InputClass"
        Identifier  "Pyra keyboard"
        MatchIsKeyboard "on"
        Option      "XkbLayout" "pyra"
        Option      "XkbModel" "pyra"
EndSection
X
echo "== 3. пользователь pyra (пароль pyra), автовход в XFCE"
id pyra >/dev/null 2>&1 || { useradd -m -G wheel,video,input,audio,storage,network -s /bin/bash pyra; echo "pyra:$USER_PASSWORD" | chpasswd; }
install -d /etc/lightdm/lightdm.conf.d
cat > /etc/lightdm/lightdm.conf.d/60-pyra.conf <<'L'
[Seat:*]
autologin-user=pyra
autologin-user-timeout=0
user-session=xfce
L
# параметры сеанса до первого входа: раскладка; DPI как в PyraOS — по умолчанию (при 144 не влезают подписи
# значков и текст панели); крышка — на усмотрение logind (там ignore)
U=/home/pyra/.config/xfce4/xfconf/xfce-perchannel-xml
install -d -o pyra -g pyra "$U"
cat > "$U/keyboards.xml" <<'X'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="keyboards" version="1.0">
  <property name="Default" type="empty">
    <property name="XkbLayout" type="string" value="pyra"/>
  </property>
</channel>
X
cat > "$U/xsettings.xml" <<'X'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xsettings" version="1.0">
  <property name="Net" type="empty">
    <property name="ThemeName" type="string" value="Adwaita"/>
    <property name="IconThemeName" type="string" value="Adwaita"/>
  </property>
  <property name="Xft" type="empty">
    <property name="Antialias" type="int" value="1"/>
  </property>
</channel>
X
cat > "$U/xfce4-power-manager.xml" <<'X'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-power-manager" version="1.0">
  <property name="xfce4-power-manager" type="empty">
    <property name="logind-handle-lid-switch" type="bool" value="true"/>
    <property name="lock-screen-suspend-hibernate" type="bool" value="false"/>
  </property>
</channel>
X
chown -R pyra:pyra /home/pyra/.config
echo "== 4. NetworkManager: конфигурация (файл сети — из secrets); сами службы переключает net-switch.sh"
cat > /etc/NetworkManager/conf.d/10-pyra.conf <<'N'
[main]
dns=systemd-resolved

[keyfile]
unmanaged-devices=interface-name:wwu*
N
[ -f /root/wifi.nmconnection ] && install -D -m 600 -o root -g root /root/wifi.nmconnection /etc/NetworkManager/system-connections/wifi.nmconnection
echo "== 5. Bluetooth: прошивка уже в /usr/lib/firmware; служба"
systemctl enable bluetooth.service
echo "== 6. ssh уже включён (sshd). Убрать временные средства ночи"
rm -rf /opt/wpa-deb /root/deb /root/pkg /root/sigs.tar /root/modem-at.sh /tmp/local.tgz /tmp/etc.tgz /etc/pacman-local.conf
systemctl disable iwd.service 2>/dev/null; pacman -R --noconfirm iwd ell 2>&1 | tail -2
echo "POST-SETUP-DONE"
