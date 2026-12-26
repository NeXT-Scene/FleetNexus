#!/usr/bin/env bash
# ==============================================================================
# FleetNexus (星枢) — Linux (systemd --user) & macOS (LaunchAgent) Node Installer
# ==============================================================================
# Usage:
#   bash scripts/install_node_unix.sh --host host:linux-gpu [--interval 30] [--workspace ~/agent-hub]
# ==============================================================================
set -euo pipefail

HOST_ID=""
INTERVAL="30"
WORKSPACE_DIR="${HOME}/agent-hub"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${REPO_ROOT}/config/fleet_topology.yaml"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST_ID="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --workspace) WORKSPACE_DIR="$2"; shift 2 ;;
    --config) CONFIG_PATH="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "${HOST_ID}" ]]; then
  echo "Usage: bash scripts/install_node_unix.sh --host <host:id> [--interval 30] [--workspace ~/agent-hub]" >&2
  exit 1
fi

if [[ ! -f "${CONFIG_PATH}" ]]; then
  cp "${REPO_ROOT}/config/fleet_topology.example.yaml" "${CONFIG_PATH}"
  echo "[FleetNexus] Initialized ${CONFIG_PATH} from example template."
fi

mkdir -p "${WORKSPACE_DIR}/logs"
PYTHON_BIN="$(command -v python3)"
FULL_PATH="/opt/homebrew/bin:/usr/local/bin:${HOME}/.local/bin:${HOME}/.npm-global/bin:/usr/bin:/bin:/usr/sbin:/sbin"
OS_NAME="$(uname -s)"

if [[ "${OS_NAME}" == "Darwin" ]]; then
  PLIST_DIR="${HOME}/Library/LaunchAgents"
  PLIST_PATH="${PLIST_DIR}/ai.nextscene.fleet-nexus.plist"
  mkdir -p "${PLIST_DIR}"
  cat > "${PLIST_PATH}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>ai.nextscene.fleet-nexus</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>-u</string>
    <string>-m</string>
    <string>fleet_nexus.dispatcher</string>
    <string>--host</string>
    <string>${HOST_ID}</string>
    <string>--config</string>
    <string>${CONFIG_PATH}</string>
    <string>--workspace</string>
    <string>${WORKSPACE_DIR}</string>
    <string>--interval</string>
    <string>${INTERVAL}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${REPO_ROOT}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${FULL_PATH}</string>
    <key>PYTHONPATH</key>
    <string>${REPO_ROOT}</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${WORKSPACE_DIR}/logs/dispatcher.out.log</string>
  <key>StandardErrorPath</key>
  <string>${WORKSPACE_DIR}/logs/dispatcher.err.log</string>
</dict>
</plist>
EOF
  launchctl unload "${PLIST_PATH}" >/dev/null 2>&1 || true
  launchctl load "${PLIST_PATH}"
  echo "[FleetNexus] macOS LaunchAgent installed & started: ${PLIST_PATH}"
else
  UNIT_DIR="${HOME}/.config/systemd/user"
  UNIT_PATH="${UNIT_DIR}/fleet-nexus.service"
  mkdir -p "${UNIT_DIR}"
  cat > "${UNIT_PATH}" <<EOF
[Unit]
Description=FleetNexus Multi-Agent Node Dispatcher (${HOST_ID})
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${REPO_ROOT}
Environment="PATH=${FULL_PATH}"
Environment="PYTHONPATH=${REPO_ROOT}"
ExecStart=${PYTHON_BIN} -u -m fleet_nexus.dispatcher --host ${HOST_ID} --config ${CONFIG_PATH} --workspace ${WORKSPACE_DIR} --interval ${INTERVAL}
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now fleet-nexus.service
  echo "[FleetNexus] Linux systemd user service installed & started: ${UNIT_PATH}"
fi
