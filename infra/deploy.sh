#!/bin/bash
# deploy.sh — push services to mX targets
#
# Usage:
#   ./infra/deploy.sh relay        # deploy the audio relay to VPS
#   ./infra/deploy.sh brain        # deploy Max brain to Pi 4
#   ./infra/deploy.sh all          # deploy everything
#
# Add new services by adding a deploy_<name>() function below
# and adding it to deploy_all().

set -e
VPS="root@168.231.113.54"
PI4="andy@192.168.4.1"          # Pi 4 on MaxNet — run from a MaxNet-connected device
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
SERVER="$VPS"                  # backwards-compat alias used by deploy_relay()

# ── Colours ──────────────────────────────────────────────
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}✓ $1${NC}"; }
info() { echo -e "${YELLOW}→ $1${NC}"; }

# ── Services ─────────────────────────────────────────────

deploy_relay() {
    info "Deploying mx-relay..."
    ssh "$VPS" "mkdir -p /opt/mx-relay"
    scp "$SCRIPT_DIR/relay/relay.py"         "$VPS:/opt/mx-relay/relay.py"
    scp "$SCRIPT_DIR/relay/mx-relay.service" "$VPS:/etc/systemd/system/mx-relay.service"
    ssh "$VPS" "systemctl daemon-reload && systemctl enable mx-relay && systemctl restart mx-relay"
    ok "mx-relay deployed and running"
    ssh "$VPS" "systemctl status mx-relay --no-pager -n 5"
}

deploy_brain() {
    info "Deploying Max brain to Pi 4 ($PI4)..."

    # Create directory structure on Pi 4
    ssh "$PI4" "mkdir -p /opt/max/brain /opt/max/venv"

    # Sync brain/ — exclude __pycache__ and .pyc files
    rsync -av --delete \
        --exclude '__pycache__' \
        --exclude '*.pyc' \
        --exclude 'memory/max.db' \
        --exclude 'memory/voices/' \
        --exclude 'memory/recordings/' \
        "$REPO_DIR/brain/" "$PI4:/opt/max/brain/"

    # Install / update dependencies
    info "Installing Python dependencies..."
    ssh "$PI4" "
        if [ ! -f /opt/max/venv/bin/python ]; then
            python3 -m venv /opt/max/venv
        fi
        /opt/max/venv/bin/pip install -q -r /opt/max/brain/requirements.txt
    "

    # Install systemd service
    info "Installing max-brain systemd service..."
    scp "$SCRIPT_DIR/max-brain.service" "$PI4:/tmp/max-brain.service"
    ssh "$PI4" "
        sudo mv /tmp/max-brain.service /etc/systemd/system/max-brain.service
        sudo systemctl daemon-reload
        sudo systemctl enable max-brain
        sudo systemctl restart max-brain
    "

    ok "max-brain deployed and running"
    ssh "$PI4" "sudo journalctl -u max-brain -n 20 --no-pager"
}


deploy_server() {
    info "Deploying Max brain to VPS ($VPS)..."

    ssh "$VPS" "mkdir -p /opt/max/brain /opt/max/venv"

    rsync -av --delete \
        --exclude '__pycache__' \
        --exclude '*.pyc' \
        --exclude '.venv' \
        --exclude 'memory/max.db' \
        --exclude 'memory/voices/' \
        --exclude 'memory/recordings/' \
        "$REPO_DIR/brain/" "$VPS:/opt/max/brain/"

    info "Installing Python dependencies on VPS..."
    ssh "$VPS" "
        if [ ! -f /opt/max/venv/bin/python ]; then python3 -m venv /opt/max/venv; fi
        /opt/max/venv/bin/pip install -q -r /opt/max/brain/requirements.txt
    "

    info "Installing max-brain systemd service on VPS..."
    scp "$SCRIPT_DIR/max-brain-server.service" "$VPS:/etc/systemd/system/max-brain.service"
    ssh "$VPS" "systemctl daemon-reload && systemctl enable max-brain && systemctl restart max-brain"

    ok "max-brain deployed and running on VPS"
    ssh "$VPS" "journalctl -u max-brain -n 20 --no-pager"
}

deploy_all() {
    deploy_relay
    deploy_brain
}

# ── Entry point ───────────────────────────────────────────
case "${1:-}" in
    relay)  deploy_relay  ;;
    brain)  deploy_brain  ;;
    server) deploy_server ;;
    all)    deploy_all    ;;
    *)
        echo "Usage: $0 [relay|brain|server|all]"
        echo ""
        echo "  relay   — mX audio relay on VPS (ports 5000/5001)"
        echo "  brain   — Max brain on Pi 4 (must be on MaxNet or SSH tunnel)"
        echo "  server  — Max brain on VPS 168.231.113.54"
        echo "  all     — everything"
        exit 1
        ;;
esac
