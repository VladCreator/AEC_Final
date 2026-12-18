#!/usr/bin/env bash
# Evidencia de red local. macOS: lsof/netstat (equivalentes a netstat -ano).
set -euo pipefail

echo "== Puertos TCP en escucha =="
lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null || true
echo
echo "== Puerto del panel AEC (8765) =="
lsof -nP -iTCP:8765 -sTCP:LISTEN 2>/dev/null || true
echo
echo "== Conexiones TCP establecidas =="
lsof -nP -iTCP -sTCP:ESTABLISHED 2>/dev/null || true
echo
echo "== Resumen netstat de escucha =="
netstat -anv -p tcp 2>/dev/null | grep LISTEN | head -30 || true
echo
echo "== Interfaz Wi-Fi =="
WIFI="$(networksetup -listallhardwareports 2>/dev/null | awk '/Hardware Port: Wi-Fi/{getline; print $2}' | head -1)"
if [ -n "${WIFI:-}" ]; then
  echo "Wi-Fi device: $WIFI"
  networksetup -getairportpower "$WIFI" 2>/dev/null || true
else
  echo "No se detectó interfaz Wi-Fi"
fi
echo
echo "== Interfaz Ethernet activa =="
ifconfig en0 2>/dev/null | grep -E '^en0:|status:|inet ' | head -6 || true
