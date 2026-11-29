#!/bin/bash
# Pyra, 29.11.2026: после пересборки bubblewrap — убрать временное обходное решение (выключенную
# песочницу glycin), погасить ручной X, запустить LightDM и показать, жив ли сеанс XFCE.
set -u
echo "== 1. bwrap"
/usr/local/bin/bwrap --version
echo "== 2. убрать GLYCIN_DISABLE_SANDBOX (/etc/environment, drop-in lightdm) — песочница снова включена"
sed -i '/GLYCIN_DISABLE_SANDBOX/d; /Pyra, 29.11.2026: gdk-pixbuf 2.44/d; /bubblewrap 0.13 требует mount_setattr/d; /падают на первой пиктограмме/d' /etc/environment
grep -c GLYCIN /etc/environment
rm -f /etc/systemd/system/lightdm.service.d/pyra.conf; rmdir /etc/systemd/system/lightdm.service.d 2>/dev/null
systemctl daemon-reload
echo "== 3. погасить ручной X :1 и-test-файлы"
pkill -f "Xorg :1 " ; sleep 1; rm -f /tmp/xauth1 /tmp/xorg1.log /tmp/gly-* /tmp/glytest* /tmp/shot*.xwd
echo "== 4. LightDM"
systemctl reset-failed lightdm.service; systemctl restart lightdm.service
sleep 45
systemctl is-active lightdm; systemctl show lightdm -p NRestarts
loginctl list-sessions --no-legend | grep seat0 | tail -3 | cut -c1-90
ps -u pyra -o etimes,comm | grep -E "xfce4-session|xfwm4|xfce4-panel|xfdesktop|xfsettingsd" 
echo "-- аварийные завершения за последнюю минуту:"
coredumpctl list --no-pager --since "-70s" 2>&1 | tail -6 | cut -c1-140
echo "== 5. скриншот"
runuser -u pyra -- env DISPLAY=:0 XAUTHORITY=/home/pyra/.Xauthority HOME=/home/pyra xwd -root -silent -out /tmp/shot.xwd 2>&1 | tail -1
chmod 644 /tmp/shot.xwd 2>/dev/null; ls -la /tmp/shot.xwd 2>&1 | cut -c1-80
echo "FINALIZE-DONE"
