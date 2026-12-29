<div align="center">

# FleetNexus · 星枢

**Zero-Actions-Cost Multi-Machine, Multi-Agent Orchestration Service, MCP Server & Agent Skill**  
**零 GitHub Actions 成本 · 跨系统异构算力与多智能体协同调度中枢**

[**English**](README.md) · [**简体中文**](README.zh-CN.md) · [**Gemini Auto-Allow**](docs/GEMINI_BUSINESS_AUTO_ALLOW.md) · [**Setup Guide / 安装指南**](docs/SETUP_GUIDE.md) · [**Architecture / 架构深潜**](docs/ARCHITECTURE.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3B82F6.svg)](pyproject.toml)
[![MCP Protocol](https://img.shields.io/badge/MCP-JSON--RPC%202.0-10B981.svg)](fleet_nexus/mcp_server.py)
[![Gemini Business Ready](https://img.shields.io/badge/Gemini%20Business-Auto--Allow%20Ready-4285F4.svg)](docs/GEMINI_BUSINESS_AUTO_ALLOW.md)
[![Zero Actions Cost](https://img.shields.io/badge/GitHub%20Actions%20Cost-%240-8B5CF6.svg)](#why-fleetnexus)

</div>

---

## Overview

**FleetNexus (星枢)** turns any conversational AI (**Gemini Enterprise**, **Gemini CLI**, **Google Antigravity**, **Claude Desktop / Code**, **Cursor**, **Hermes Agent**) into a centralized **Fleet Orchestrator** capable of dispatching coding, 3D/simulation, research, and RPA tasks across multiple physical workstations (**Linux GPU**, **Windows 11**, **macOS Apple Silicon**, **Lightweight Laptops**) and **24×7 Cloud VMs**.

Built and battle-tested in production by **[NeXT SCENE](https://github.com/NeXT-Scene)**, FleetNexus ships **three layers in one cohesive open-source package**:

1. **Standard MCP Server (`fleet_nexus/mcp_server.py`)** — JSON-RPC 2.0 over `stdio` & HTTP exposing 5 tools (`fleet_list_nodes`, `fleet_recommend_route`, `fleet_dispatch_task`, `fleet_get_task_status`, `fleet_trigger_pipeline_event`).
2. **Portable Agent Skill (`skills/fleet-nexus/`)** — Drop-in bilingual `SKILL.md` (`SKILL.md` + `SKILL.zh-CN.md`) + zero-dependency `scripts/fleet_cli.py` for Gemini Enterprise, Antigravity, Claude Code, and Agent Registry.
3. **Node Supervisor & Cloudflare Edge Event Bus (`fleet_nexus/dispatcher.py` + `cloudflare-worker/`)** — Cross-platform background daemon (`systemd`, `LaunchAgent`, Windows `Scheduled Task`) + Cloudflare Worker for zero-popup Notion/GitHub sync, KV-coalesced heartbeats, **4-engine model quota cascade**, **instant Feishu/Lark Bot + Google Chat/Slack/WeCom push**, and **`Auto-Next on PASS` autonomous multi-hop pipelines**.

![FleetNexus Architecture](docs/assets/fleetnexus-architecture.svg)

---

## Why FleetNexus?

| Capability | Single-Host IDE Agent | GitHub Actions Runners | **FleetNexus (星枢)** |
| :--- | :--- | :--- | :--- |
| **Target Hardware** | Current laptop only | Cloud VMs or fragile self-hosted runners | **Linux CUDA + Win11 UE5/Blender + macOS Xcode + Cloud** |
| **CI / Actions Bill** | $0 | Per-minute billing / strict quotas | **$0 GitHub Actions cost** (local pull + Edge Worker) |
| **Dual-Boot Safety** | None | Fails or double-claims | **Physical Dual-Boot Mutex** (`Waiting Host Boot`) |
| **Multi-Engine Quota Failover** | Manual switch on `429` | Hard failure on `429` | **3-Tier Auto Cascade** (`Antigravity` → `Helium` → `Codex` → `Hermes`) |
| **Proactive Push & Chaining** | Passive (waits for user prompt) | Static YAML workflows | **Instant Feishu/Chat Push + Bounded `Auto-Next on PASS` (Max 5 Hops)** |
| **Confirmation Popups** | Frequent per-tool `Allow` clicks | N/A | **Zero `Allow` popups** via Edge REST state commits |
| **Self-Healing & Block Telemetry (v1.2)** | Stops dead on local config/MCP/env errors | Manual log hunting & re-runs | **Full-chain continuation + `Auto-Repair Pass` + Codex MCP auto-isolation + scrubbed `[BLOCK_DIAGNOSTIC]` log commit/return** |

---

## Execution Lifecycle, Quota Cascade & `Auto-Next` Loop

![FleetNexus Pipeline & Quota Flow](docs/assets/fleetnexus-pipeline-flow.svg)

```mermaid
sequenceDiagram
    autonumber
    actor User as User / Architect
    participant Orch as Gemini / MCP Client
    participant Notion as Notion Dispatch Queue
    participant Edge as Cloudflare Edge Worker
    participant Node as Target Node Daemon
    participant Notify as Feishu Bot / GChat / Slack

    User->>Orch: "Refactor ROS2 CUDA filter & run unit tests"
    Orch->>Orch: fleet_recommend_route -> host:linux-gpu (antigravity + review:codex)
    Orch->>Notion: fleet_dispatch_task (Status = Queued, Auto-Advance = Auto-Next on PASS)
    Node->>Notion: Poll queued tasks for host:linux-gpu (<30s)
    Node->>Node: Create isolated git worktree (fleet/*)
    alt Primary Quota Available
        Node->>Node: agy --model gemini-pro-orchestrator (Carbon -> Opus 5.5 / Helium)
    else HTTP 429 / Pool Exhausted
        Node->>Node: Cascade -> gemini-helium-high -> codex (gpt-6.3-astra)
    end
    Node->>Node: Blind Cross-Review via codex -m gpt-6.2-sol + Open Draft PR
    Node->>Notion: PATCH Status = Review Ready + [RECEIPT_META]
    Node->>Edge: POST /api/task-event (PASS + PR URL + Next Task Spec)
    Edge->>Notion: Mint Hop N+1 (if Hop <= 5 & passes Risk Gate) + Set Notified = true
    Edge->>Notify: Push real-time completion card to Feishu / Chat
```

---

## Four-Engine Model Routing & Quota Policy

FleetNexus natively coordinates **4 heterogeneous agent engines** with deterministic model-tier rules configurable in `config/fleet_topology.yaml` and `.env`:

| Engine | Primary Role | Default Model / Mode | Blind Review / Fallback Role |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** (`agy`) | Full-stack architecture & multi-file repo engineering | **`orchestrator`** (`gemini-pro-orchestrator`: **Carbon** planner + **Claude Opus 5.5** / **Helium** executor) | Reads `agy-powertools` quota samples (read-only); auto-downgrades to `gemini-helium-high` on `429`, then fails over to `codex` |
| **OpenAI Codex** (`codex exec`) | 3D modeling pipelines, shaders & complex systems dev | **`gpt-6.3-astra`** (auto-adds `--skip-git-repo-check` outside Git repos) | Uses **`gpt-6.2-sol`** when performing independent read-only blind review (`review:codex`) behind Antigravity |
| **Hermes Agent** (`hermes`) | Multi-profile ops, research & lightweight coding | **`--model auto --source cli`** with isolated `-p <profile>` contexts | Acts as resilient tertiary fallback when primary coding pools are in cooldown |
| **WorkBuddy** (`workbuddy`) | Invoices, legal doc checks & desktop RPA | **`hy4.1-flash`** via controlled `workbuddy-inbox/` packet protocol | Strictly isolated on lightweight nodes; never touches protected code branches |

---

## 5-Minute Quickstart

### 1. Clone & Initialize Config
```bash
git clone https://github.com/NeXT-Scene/FleetNexus.git
cd FleetNexus
pip install -e .

# Run the bilingual setup doctor & initialize .env + config/fleet_topology.yaml
python3 scripts/setup_wizard.py --lang en --init-files
```

### 2. One-Command Notion Dispatch Queue Provisioning
Share any parent Notion page with your Notion Internal Integration, then run:
```bash
export NOTION_API_KEY="ntn_your_integration_secret"
python3 scripts/provision_notion_hub.py --parent-page-id <YOUR_32_CHAR_PAGE_ID> --write-env
```
This automatically creates the **FleetNexus · Multi-Agent Dispatch Queue** database with all status, host, engine, `Notified`, and `Auto-Next on PASS` pipeline columns, and saves `NOTION_DISPATCH_DB_ID` to `.env` (`chmod 600`).

### 3. Deploy Cloudflare Edge Sync Worker (Free Tier Safe)
```bash
cd cloudflare-worker
npx wrangler secret put CF_SYNC_TOKEN
npx wrangler secret put NOTION_API_KEY
npx wrangler secret put NOTION_DISPATCH_DB_ID
# Optional: Feishu OpenAPI Bot push
npx wrangler secret put FEISHU_APP_ID
npx wrangler secret put FEISHU_APP_SECRET
npx wrangler secret put FEISHU_RECEIVE_ID
npx wrangler deploy
```

### 4. Install Background Node Daemons Across Your Machines
- **Linux (`systemd --user`) or macOS (`LaunchAgent`)**:
  ```bash
  bash scripts/install_node_unix.sh --host host:linux-gpu
  # On macOS Apple Silicon:
  bash scripts/install_node_unix.sh --host host:mac-studio
  ```
- **Windows 11 (`Scheduled Task`)**:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/install_node_windows.ps1 -HostId "host:win-3d"
  ```
- **Optional Cross-OS Passwordless SSH Mesh**:
  ```bash
  bash scripts/setup_ssh_mesh.sh
  ```

### 5. Enable Zero-Popup Auto-Allow in Gemini Business / Enterprise (`gemini-allow`)
In **Gemini Business / Team / Enterprise**, configuring `Workspace data permissions` alone only covers Google Workspace apps, and leaving GitHub or Notion MCP tools on `Allow if safe` (`AUTO_GUARDIAN`) still prompts `Agent needs your permission -> Allow` on state-mutating writes (`issue_write`, `notion-create-pages`). Apply FleetNexus's tiered connector matrix (**86/98 GitHub tools** + **50/79 Notion tools** set to `Allow`, while keeping destructive `delete_*` / `create_repository` tools locked to `Ask`):

```bash
# Option A: Print the 2-minute Admin Console (`gemini.admin.google.com`) checklist
fleet-nexus gemini-allow checklist --lang en

# Option B: Generate (or `--dispatch`) a safe one-shot setup prompt for a local browser agent
fleet-nexus gemini-allow agent-prompt --lang en --allow-orgs "your-org"
```
👉 Full bilingual walkthrough: [**`docs/GEMINI_BUSINESS_AUTO_ALLOW.md`**](docs/GEMINI_BUSINESS_AUTO_ALLOW.md)

---

## Connect as an MCP Server or Agent Skill

### Option A: Standard MCP Server (`mcpServers` JSON)
Add this block to **Gemini CLI** (`~/.gemini/settings.json`), **Antigravity**, **Claude Desktop / Claude Code**, **Cursor** (`.cursor/mcp.json`), or **Hermes**:

```json
{
  "mcpServers": {
    "fleet-nexus": {
      "command": "python3",
      "args": ["-m", "fleet_nexus.mcp_server", "--config", "/path/to/FleetNexus/config/fleet_topology.yaml"],
      "cwd": "/path/to/FleetNexus",
      "env": {
        "PYTHONPATH": "/path/to/FleetNexus"
      }
    }
  }
}
```

### Option B: Install as an Agent Skill (`SKILL.md`)
Copy `skills/fleet-nexus/` into your agent's `skills/` directory (or import via Gemini Enterprise Agent Registry) to grant zero-config routing (`scripts/fleet_cli.py route | dispatch | status | gemini-allow`).

---

## Repository Layout

```text
FleetNexus/
├── config/
│   ├── fleet_topology.example.yaml       # Host capabilities, dual-boot mutex, keyword & 4-engine rules
│   ├── fleet_topology.example.json       # Zero-dependency JSON twin when PyYAML is absent
│   ├── gemini_connector_policies.yaml    # Tiered GitHub (98) & Notion (79) Auto-Allow matrix
│   └── gemini_connector_policies.json    # Zero-dependency JSON twin for connector governance
├── fleet_nexus/
│   ├── dispatcher.py                     # Node daemon, worktree isolator, quota cascade & webhook client
│   ├── gemini_governance.py              # Gemini Business/Enterprise Auto-Allow planner & prompt builder
│   ├── mcp_server.py                     # JSON-RPC 2.0 MCP server (6 tools over stdio + --http-port)
│   └── cli.py                            # Unified `fleet-nexus` CLI (doctor|route|dispatch|status|gemini-allow|mcp|daemon)
├── cloudflare-worker/
│   ├── cf_sync_worker.js                 # Edge heartbeat KV coalescer, GitHub webhook, Feishu push & Auto-Next
│   └── wrangler.toml                     # Cloudflare Worker + 10-min zero-cost Cron trigger config
├── skills/fleet-nexus/                   # Reusable Agent Skill (EN SKILL.md + ZH SKILL.zh-CN.md + CLI + TEST.md)
├── scripts/                              # Setup wizard, Notion DB provisioner, Unix/Win installers, SSH mesh
├── templates/AGENTS.md                   # Drop-in safety contract for target code repositories
├── docs/                                 # Bilingual Gemini Auto-Allow Guide, Setup Guide, Architecture & SVGs
└── tests/test_fleet_nexus.py             # Unit, MCP protocol, Gemini Auto-Allow, quota cascade & hygiene tests
```

---

## Verification & Security Guardrails

```bash
# Run the full unit, MCP JSON-RPC, quota cascade & zero-secret hygiene test suite
python3 -m unittest discover -s tests -v
```

- **Branch & Worktree Safety**: Every repo task runs inside an isolated `.agy-worktrees/<repo>-<branch>` directory and opens a **Draft PR**—never pushing directly to `main`.
- **Bounded Autonomy**: `Auto-Next on PASS` enforces `Max Hops = 5` and blocks high-risk destructive keywords (`rm -rf`, `drop table`, `force push`, `publish release`).
- **Zero Hardcoded Secrets**: All tokens and IDs live exclusively in `.env` (`0600`) or Cloudflare Worker Secrets.

---

## License

Released under the [MIT License](LICENSE). Built with ❤️ by **[NeXT SCENE](https://github.com/NeXT-Scene)**.
