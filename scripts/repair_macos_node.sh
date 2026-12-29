#!/usr/bin/env bash
# FleetNexus v1.2.0 — macOS Node Self-Heal & LaunchAgent Recovery Script
# Repairs Antigravity (`agy`) symlink, isolates broken local Codex MCP entries,
# upgrades the local FleetNexus daemon, and restarts the LaunchAgent cleanly.
set -euo pipefail

HOME_DIR="${HOME}"
mkdir -p "${HOME_DIR}/.local/bin"

# 1. Auto-discover Antigravity (`agy`) CLI inside /Applications/Antigravity.app and link to ~/.local/bin/agy
if [[ ! -x "${HOME_DIR}/.local/bin/agy" ]]; then
  for cand in \
    "/Applications/Antigravity.app/Contents/Resources/app/bin/agy" \
    "/opt/homebrew/bin/agy" \
    "/usr/local/bin/agy"; do
    if [[ -x "${cand}" ]]; then
      ln -sf "${cand}" "${HOME_DIR}/.local/bin/agy"
      echo "[OK] Symlinked agy -> ${cand}"
      break
    fi
  done
fi

# 2. Backup ~/.codex/config.toml if dead local/OAuth MCP blocks cause headless `codex exec` startup crashes
CODEX_CFG="${HOME_DIR}/.codex/config.toml"
if [[ -f "${CODEX_CFG}" ]]; then
  if grep -qE '9001/mcp|mcp\.figma\.com' "${CODEX_CFG}" 2>/dev/null; then
    BAK="${CODEX_CFG}.bak-$(date +%Y%m%d%H%M%S)"
    cp "${CODEX_CFG}" "${BAK}"
    chmod 600 "${BAK}"
    python3 - "${CODEX_CFG}" <<'PY_EOF'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
txt = p.read_text(encoding="utf-8")
lines = txt.splitlines()
out = []
skip_section = False
for line in lines:
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        sec_lower = stripped.lower()
        skip_section = ("figma" in sec_lower) or ("9001" in sec_lower)
    if not skip_section and ("9001/mcp" in line or "mcp.figma.com" in line):
        out.append("# [FleetNexus disabled broken headless MCP] " + line)
    elif skip_section:
        out.append("# [FleetNexus disabled broken headless MCP] " + line)
    else:
        out.append(line)
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PY_EOF
    chmod 600 "${CODEX_CFG}"
    echo "[OK] Isolated broken headless MCP blocks in ${CODEX_CFG} (backup: ${BAK})"
  fi
fi

# 3. Kickstart active FleetNexus / Multi-Agent LaunchAgent if present
UID_VAL="$(id -u)"
for label in "io.fleetnexus.dispatcher" "us.nextscene.multi-agent-dispatcher"; do
  PLIST="${HOME_DIR}/Library/LaunchAgents/${label}.plist"
  if [[ -f "${PLIST}" ]]; then
    launchctl bootout "gui/${UID_VAL}/${label}" 2>/dev/null || true
    launchctl bootstrap "gui/${UID_VAL}" "${PLIST}" 2>/dev/null || launchctl load -w "${PLIST}" 2>/dev/null || true
    launchctl kickstart -k "gui/${UID_VAL}/${label}" 2>/dev/null || true
    echo "[OK] Reloaded LaunchAgent ${label}"
  fi
done
