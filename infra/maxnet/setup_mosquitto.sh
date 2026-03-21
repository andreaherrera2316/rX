#!/usr/bin/env bash
# setup_mosquitto.sh — Install and configure Mosquitto MQTT broker on Pi 4
#
# Run once after first boot.
# Mosquitto listens on port 1883 — all MaxNet devices are trusted (no auth).
#
# MQTT is used for command/status messages between brain and peripherals:
#   Glove publishes:      max/glove/orientation, max/glove/status
#   Brain publishes:      max/air_scout/command, max/ground_scout/command
#   Peripherals publish:  max/{type}/status
#
# Audio streams (Ear) bypass MQTT and use raw TCP directly (too high bandwidth).
#
# Usage:
#   chmod +x setup_mosquitto.sh
#   sudo ./setup_mosquitto.sh

set -euo pipefail

CONF_SRC="$(dirname "$0")/mosquitto.conf"
CONF_DST="/etc/mosquitto/conf.d/maxnet.conf"

echo "=== Mosquitto MQTT Broker Setup ==="

# ── Install ───────────────────────────────────────────────────────────────────
echo "Installing mosquitto..."
apt-get update -qq
apt-get install -y mosquitto mosquitto-clients

# ── Configure ─────────────────────────────────────────────────────────────────
echo "Writing config to $CONF_DST ..."
mkdir -p "$(dirname "$CONF_DST")"

if [[ -f "$CONF_SRC" ]]; then
    cp "$CONF_SRC" "$CONF_DST"
    echo "  (from $CONF_SRC)"
else
    # Inline fallback if running without the full repo
    cat > "$CONF_DST" << 'EOF'
# maxnet.conf — Mosquitto config for MaxNet
listener 1883
allow_anonymous true
persistence true
persistence_location /var/lib/mosquitto/
log_dest syslog
log_type error
log_type warning
log_type information
max_keepalive 120
EOF
    echo "  (inline config — no mosquitto.conf found)"
fi

# ── Enable and start ──────────────────────────────────────────────────────────
echo "Enabling and starting mosquitto..."
systemctl enable mosquitto
systemctl restart mosquitto
sleep 1

echo ""
echo "=== Mosquitto is running ==="
systemctl status mosquitto --no-pager -n 3

echo ""
echo "  Port:   1883 (all interfaces, no auth)"
echo ""
echo "Test from any MaxNet device:"
echo "  Subscribe: mosquitto_sub -h 192.168.4.1 -t 'max/#' -v"
echo "  Publish:   mosquitto_pub -h 192.168.4.1 -t 'max/test' -m 'hello'"
echo ""
echo "Test locally on Pi 4:"
echo "  mosquitto_sub -t 'max/#' -v &"
echo "  mosquitto_pub -t 'max/brain/status' -m '{\"online\":true}'"
