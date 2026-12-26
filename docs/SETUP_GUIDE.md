# FleetNexus Setup & Deployment Guide · 完整安装与配置指南 (EN / 中文)

This guide walks through setting up a full **FleetNexus** cluster from scratch in both **English** and **Simplified Chinese (简体中文)**.

---

## Part 1 — Prerequisites / 环境准备

| Component / 组件 | Requirement / 版本要求 | Purpose / 用途 |
| :--- | :--- | :--- |
| `Python` | `>= 3.10` | Runs `fleet-nexus` CLI, Node Dispatcher & MCP Server |
| `Git` + `gh` CLI | Authenticated (`gh auth status`) | Creates isolated Git worktrees & Draft PRs |
| Agent CLIs (1 or more) | `agy` / `codex` / `hermes` / `workbuddy` | Executes tasks locally on each compute node |
| Notion Integration | Internal Integration Token (`ntn_...`) | Provides visual queue & zero-popup status dashboard |
| Cloudflare Account | Free Workers plan (`npx wrangler`) | Hosts Edge Heartbeat KV, Webhook Sync & Feishu Push |

---

## Part 2 — Step-by-Step Setup (English)

### Step 1: Initialize Local Configuration
```bash
git clone https://github.com/NeXT-Scene/FleetNexus.git
cd FleetNexus
pip install -e .
python3 scripts/setup_wizard.py --lang en --init-files
```
Edit `config/fleet_topology.yaml` to list your machines (`host:linux-gpu`, `host:win-3d`, `host:mac-studio`, etc.), dual-boot `mutex_groups`, and routing keywords.

### Step 2: Provision the Notion Dispatch Queue Database
1. Create an Internal Integration at `https://www.notion.so/profile/integrations` and copy the `ntn_...` secret.
2. Open a parent Notion page -> `...` -> **Connections** -> connect your integration.
3. Run the automated provisioner:
   ```bash
   export NOTION_API_KEY="ntn_..."
   python3 scripts/provision_notion_hub.py --parent-page-id <32_CHAR_PAGE_ID> --write-env
   ```

### Step 3: Configure Feishu / Lark Bot or Chat Webhooks
- **Feishu / Lark OpenAPI Bot (Recommended for Direct DM Push)**:
  1. In Feishu Open Platform (`https://open.feishu.cn/app`), open an existing custom app (or create one) with **Bot** capability and `im:message` / `im:message:send_as_bot` permissions.
  2. Set `FEISHU_APP_ID`, `FEISHU_APP_SECRET`, and `FEISHU_RECEIVE_ID` (`ou_...` Open ID for DM or `oc_...` Chat ID for group) in `.env` and Cloudflare Worker secrets.
- **Google Chat / Slack / WeCom Incoming Webhooks**:
  - Paste webhook URLs into `GOOGLE_CHAT_WEBHOOK_URL`, `SLACK_WEBHOOK_URL`, or `WECOM_WEBHOOK_URL`.

### Step 4: Deploy Cloudflare Edge Sync Worker
```bash
cd cloudflare-worker
# Optional: Create KV namespace for cross-node heartbeat persistence
npx wrangler kv namespace create FLEET_KV
# Uncomment [[kv_namespaces]] in wrangler.toml and paste the returned id

npx wrangler secret put CF_SYNC_TOKEN
npx wrangler secret put GITHUB_WEBHOOK_SECRET
npx wrangler secret put NOTION_API_KEY
npx wrangler secret put NOTION_DISPATCH_DB_ID
npx wrangler secret put FEISHU_APP_ID
npx wrangler secret put FEISHU_APP_SECRET
npx wrangler secret put FEISHU_RECEIVE_ID
npx wrangler deploy
```
Copy the deployed `https://fleet-nexus-edge-sync.<subdomain>.workers.dev` URL into `CF_SYNC_BASE_URL` in `.env` on each node.

### Step 5: Bootstrap Cross-OS Passwordless SSH & Node Services
1. Run `bash scripts/setup_ssh_mesh.sh` to generate Ed25519 keys and follow its Linux/macOS/Windows OpenSSH authorization commands.
2. Register the background daemon on each machine:
   - **Linux / macOS**: `bash scripts/install_node_unix.sh --host <host:id>`
   - **Windows 11**: `powershell -ExecutionPolicy Bypass -File scripts/install_node_windows.ps1 -HostId "<host:id>"`

### Step 6: Configure Gemini Business / Enterprise Per-Tool Auto-Allow (`gemini.admin.google.com`)
To prevent `Agent needs your permission -> Allow` popups on GitHub `issue_write` and Notion `notion-create-pages` / `notion-update-page` calls, apply the FleetNexus 3-tier connector matrix (`Allow` for routine reads & Dual-Ledger writes, `Ask` for destructive deletes, `Allow if safe` for remaining tools):
```bash
fleet-nexus gemini-allow checklist --lang en
# Or generate a one-shot local browser-agent setup prompt:
fleet-nexus gemini-allow agent-prompt --lang en --allow-orgs "your-org"
```
See [`docs/GEMINI_BUSINESS_AUTO_ALLOW.md`](GEMINI_BUSINESS_AUTO_ALLOW.md) for full details.

---

## 第二部分 — 完整中文安装与排障指南

### 1. 初始化配置与密钥隔离
```bash
python3 scripts/setup_wizard.py --lang zh --init-files
```
- 所有敏感凭证统一保存在本机 `.env`（权限自动设为 `0600`）或 `~/.config/fleet-nexus/.env`，切勿写入 `config/fleet_topology.yaml`。

### 2. 一键初始化 Notion 跨机调度总表
```bash
export NOTION_API_KEY="ntn_你的密钥"
python3 scripts/provision_notion_hub.py --parent-page-id <父页面32位ID> --write-env
```
该命令会自动建好 `Status`、`Target Host`、`Primary Engine`、`Cross Review`、`Notified`、`Pipeline ID`、`Pipeline Hop`、`Auto-Advance`、`Next Task Spec` 等全部字段。

### 3. 飞书机器人无缝复用技巧（无需新建重复应用）
如果你在某台主力机（如搭载 Hermes / OpenClaw 的 Mac 或 Linux）上已经配置过飞书自建应用机器人：
1. 直接复用该应用的 `FEISHU_APP_ID`、`FEISHU_APP_SECRET` 以及你的个人 `ou_...` Open ID（`FEISHU_RECEIVE_ID`）。
2. 将上述三个变量写入 Cloudflare Worker Secrets（`npx wrangler secret put ...`）。
3. 此后无论是哪台机器完成开发、触发额度冷却还是自动续派下一跳，都会通过飞书私聊实时推送给你，且**全程零客户端 `Allow` 授权弹窗**！

### 4. 开启 Gemini Business / Enterprise 连接器自动免审批（消除建 Issue / 写 Notion 弹窗）
在 `gemini.admin.google.com` 中仅开启 `Workspace data permissions` 或将连接器设为 `Allow if safe`（`AUTO_GUARDIAN`）仍会在建 GitHub Issue 或写 Notion 队列时触发人工确认卡片。执行以下命令输出中文分步清单或生成本地浏览器 Agent 一键代配指令：
```bash
fleet-nexus gemini-allow checklist --lang zh
fleet-nexus gemini-allow agent-prompt --lang zh --allow-orgs "your-org"
```
详细矩阵说明见 [`docs/GEMINI_BUSINESS_AUTO_ALLOW.md`](GEMINI_BUSINESS_AUTO_ALLOW.md)。

### 5. 常见跨平台排坑记录（Battle-Tested Gotchas）
1. **Windows 11 OpenSSH 公钥不生效**：Windows 对管理员账户默认忽略 `~/.ssh/authorized_keys`，必须写入 `C:\ProgramData\ssh\administrators_authorized_keys` 并用 `icacls.exe` 仅保留 `SYSTEM` 与 `Administrators` 权限（`scripts/setup_ssh_mesh.sh` 已内置一键命令）。
2. **本地代理导致 `*.workers.dev` 或飞书接口偶发 SSL EOF**：`fleet_nexus/dispatcher.py` 中的 `HttpHelper` 已内置自动无代理直连重试（`ProxyHandler({})`），无需手工切换系统代理。
3. **Cloudflare KV 免费层每日 1,000 次写入上限**：客户端与 Worker 双端均已启用写合并（双系统互斥节点每 15 分钟持久化一次，普通节点每 60 分钟一次），4~10 台机器全天候运行每天仅消耗约 120~250 次写入。
