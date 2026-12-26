#!/usr/bin/env bash
# ==============================================================================
# FleetNexus (星枢) — Cross-OS Passwordless SSH Mesh Helper (Linux / macOS / Win11)
# ==============================================================================
# Solves the 3 most common cross-platform SSH pitfalls:
#   1. Generates an Ed25519 key (`~/.ssh/id_ed25519`) if absent.
#   2. Prints safe one-liners to authorize the key on Linux/macOS (`~/.ssh/authorized_keys`,
#      chmod 700/600) AND Windows OpenSSH (`C:\ProgramData\ssh\administrators_authorized_keys`
#      with mandatory SYSTEM + Administrators ACLs).
#   3. Emits a resilient `~/.ssh/config` snippet with Tailscale -> LAN fallback.
# ==============================================================================
set -euo pipefail

KEY_FILE="${HOME}/.ssh/id_ed25519"
mkdir -p "${HOME}/.ssh"
chmod 700 "${HOME}/.ssh"

if [[ ! -f "${KEY_FILE}" ]]; then
  ssh-keygen -t ed25519 -N "" -C "fleetnexus@$(hostname)" -f "${KEY_FILE}"
  echo "[FleetNexus] Generated new Ed25519 SSH key: ${KEY_FILE}"
fi

PUB_KEY="$(cat "${KEY_FILE}.pub")"

cat <<EOF
================================================================================
FleetNexus Cross-OS SSH Mesh Setup / 跨平台免密 SSH 组网指引
================================================================================

Your Public Key / 当前节点公钥:
  ${PUB_KEY}

[A] Authorize on Linux or macOS Peer / 在目标 Linux 或 macOS 节点执行:
--------------------------------------------------------------------------------
mkdir -p ~/.ssh && chmod 700 ~/.ssh && \\
grep -qxF '${PUB_KEY}' ~/.ssh/authorized_keys 2>/dev/null || echo '${PUB_KEY}' >> ~/.ssh/authorized_keys && \\
chmod 600 ~/.ssh/authorized_keys

[B] Authorize on Windows 11 Administrator OpenSSH / 在目标 Windows 11 (管理员 PowerShell) 执行:
    (Note: Windows ignores ~/.ssh/authorized_keys for Administrator accounts!)
--------------------------------------------------------------------------------
\$pub = "${PUB_KEY}"
\$authFile = "C:\ProgramData\ssh\administrators_authorized_keys"
if (-not (Test-Path \$authFile)) { New-Item -ItemType File -Path \$authFile -Force | Out-Null }
if (-not (Select-String -Path \$authFile -SimpleMatch \$pub -Quiet)) { Add-Content -Path \$authFile -Value \$pub -Encoding Ascii }
icacls.exe \$authFile /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"
Restart-Service sshd

[C] Optional Tailscale + LAN Fallback (~/.ssh/config):
--------------------------------------------------------------------------------
Host linux-gpu
    User ubuntu
    IdentityFile ~/.ssh/id_ed25519
    StrictHostKeyChecking accept-new
    ProxyCommand sh -c 'nc -w 3 100.64.0.10 %p 2>/dev/null || nc -w 3 192.168.1.10 %p'
EOF
