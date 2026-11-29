#!/bin/bash
# Pyra: перевести Wi-Fi с временной связки (wpa_supplicant@wlan0 + systemd-networkd) на NetworkManager.
# Запускать detached (systemd-run): текущее соединение по Wi-Fi при этом рвётся на ~20 с.
set -u
systemctl disable --now wpa_supplicant@wlan0.service systemd-networkd.service 2>&1 | tail -2
systemctl enable --now NetworkManager.service 2>&1 | tail -2
systemctl restart systemd-resolved.service
ip link set wlan0 up
logger -t pyra-net-switch "switched to NetworkManager"
