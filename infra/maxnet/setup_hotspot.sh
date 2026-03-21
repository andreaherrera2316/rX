#!/usr/bin/env bash
# setup_hotspot.sh — Configure Pi 4 as the MaxNet WiFi access point
#
# Run once after first boot of Raspberry Pi OS (Bookworm / 2024+).
# Uses NetworkManager (nmcli) which is the default on current Pi OS.
#
# Result:
#   Pi 4 broadcasts SSID "MaxNet" on wlan0
#   Pi 4 static IP: 192.168.4.1
#   DHCP range: 192.168.4.10 – 192.168.4.254
#   Internet sharing: via eth0 (plug in ethernet cable for internet)
#
# Peripherals: connect to "MaxNet", point at 192.168.4.1
# Remote access: handled separately via Tailscale (see README)
#
# Usage:
#   chmod +x setup_hotspot.sh
#   sudo ./setup_hotspot.sh
#   # Optional: change password
#   sudo ./setup_hotspot.sh MyPassword

set -euo pipefail

SSID="MaxNet"
PASSWORD="${1:-MaxNetPassword}"   # pass as $1 or use default
INTERFACE="wlan0"
IP="192.168.4.1/24"

echo "=== MaxNet Hotspot Setup ==="
echo "  SSID:      $SSID"
echo "  Interface: $INTERFACE"
echo "  IP:        ${IP%/*}"
echo "  Password:  $PASSWORD"
echo ""

# ── Require NetworkManager ────────────────────────────────────────────────────
if ! command -v nmcli &>/dev/null; then
    echo "ERROR: nmcli not found. Install NetworkManager:"
    echo "  sudo apt install network-manager"
    exit 1
fi

# ── Remove existing MaxNet profile if present ─────────────────────────────────
if nmcli -t -f NAME connection show | grep -q "^MaxNet$"; then
    echo "Removing existing MaxNet profile..."
    nmcli connection delete MaxNet
fi

# ── Create the access point ───────────────────────────────────────────────────
echo "Creating MaxNet access point..."
nmcli connection add \
    type wifi \
    ifname "$INTERFACE" \
    con-name MaxNet \
    autoconnect yes \
    ssid "$SSID" \
    mode ap \
    ipv4.method shared \
    ipv4.addresses "$IP" \
    wifi-sec.key-mgmt wpa-psk \
    wifi-sec.psk "$PASSWORD" \
    wifi.band bg \
    wifi.channel 6

# ── Bring it up ───────────────────────────────────────────────────────────────
echo "Starting MaxNet..."
nmcli connection up MaxNet

echo ""
echo "=== MaxNet is UP ==="
echo "  SSID:      $SSID"
echo "  Password:  $PASSWORD"
echo "  Pi 4 IP:   192.168.4.1"
echo ""
echo "  Peripheral config: WIFI_SSID=\"$SSID\", BRAIN_HOST=\"192.168.4.1\""
echo "  Internet: connect eth0 for shared internet access"
echo ""
echo "  Hotspot starts automatically on reboot (autoconnect yes)"
echo ""

# ── Write the password to config hint ────────────────────────────────────────
echo "NOTE: Update firmware/devices/max-node-pico/src/config.rs:"
echo "  WIFI_PASSWORD: \"$PASSWORD\""
