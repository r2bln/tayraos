#!/bin/sh
# После «тёплого» рестарта Pyra USB-хаб usb3503 иногда не определяется: нет устройства 1-2, а с ним
# пропадают модем и порты USB. Переподключение драйвера хаба возвращает его (проверено 29.11.2026).
for i in $(seq 1 20); do [ -e /sys/bus/usb/devices/1-2 ] && exit 0; sleep 1; done
echo 0-0008 > /sys/bus/i2c/drivers/usb3503/unbind 2>/dev/null; sleep 2
echo 0-0008 > /sys/bus/i2c/drivers/usb3503/bind
for i in $(seq 1 20); do
    [ -e /sys/bus/usb/devices/1-2 ] && { logger -t pyra-usb-hub "хаб переопределён после рестарта"; exit 0; }
    sleep 1
done
logger -t pyra-usb-hub "хаб 1-2 не появился"
exit 1
