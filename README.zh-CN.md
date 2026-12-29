<div align="center">

# FleetNexus · 星枢

**零 GitHub Actions 成本 · 跨设备异构算力与多智能体协同调度服务 / MCP Server / Agent Skill**  
**Zero-Actions-Cost Multi-Machine, Multi-Agent Orchestration Service, MCP Server & Agent Skill**

[**English**](README.md) · [**简体中文**](README.zh-CN.md) · [**Gemini 免弹窗配置**](docs/GEMINI_BUSINESS_AUTO_ALLOW.md) · [**安装与配置指南**](docs/SETUP_GUIDE.md) · [**架构设计深潜**](docs/ARCHITECTURE.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3B82F6.svg)](pyproject.toml)
[![MCP Protocol](https://img.shields.io/badge/MCP-JSON--RPC%202.0-10B981.svg)](fleet_nexus/mcp_server.py)
[![Gemini Business Ready](https://img.shields.io/badge/Gemini%20Business-零弹窗直通-4285F4.svg)](docs/GEMINI_BUSINESS_AUTO_ALLOW.md)
[![Zero Actions Cost](https://img.shields.io/badge/GitHub%20Actions%20Cost-%240-8B5CF6.svg)](#为什么选择-fleetnexus)

</div>

---

## 项目简介

**FleetNexus（星枢）** 让任何对话式 AI（**Gemini Enterprise**、**Gemini CLI**、**Google Antigravity**、**Claude Desktop / Code**、**Cursor**、**Hermes Agent**）化身为**跨设备算力总控台（Conversational Orchestrator）**——只需一句话，即可将代码重构、ROS2/CUDA 具身仿真、Unreal/Blender 3D 管线、Xcode 编译及桌面票据 RPA 任务精准派发到多台本地物理工作站（**Linux GPU 主机**、**Windows 11 创作工作站**、**macOS Apple Silicon**、**轻量办公本**）与 **7×24 云端服务器**协同执行。

本项目由 **[NeXT SCENE](https://github.com/NeXT-Scene)** 在真实多机生产集群中打磨开源，采用**「三位一体（3-in-1）」**形态交付：

1. **标准 MCP Server（`fleet_nexus/mcp_server.py`）**：同时支持 `stdio` 与 HTTP JSON-RPC 2.0，内置 5 个标准工具（节点探测、硬件与模型路由推荐、跨机派单、无弹窗状态读取、实时事件推送）。
2. **开箱即用 Agent Skill（`skills/fleet-nexus/`）**：内置中英双语 `SKILL.md` 与零外部依赖脚本 `scripts/fleet_cli.py`，可直接导入 Gemini Enterprise、Antigravity 或 Claude Code。
3. **跨平台节点守护服务 + Cloudflare 边缘事件总线（`fleet_nexus/dispatcher.py` + `cloudflare-worker/`）**：支持 Linux `systemd`、macOS `LaunchAgent` 与 Windows `计划任务` 开机自启；结合 Cloudflare Worker 实现双账本同步、KV 心跳合并写、**四引擎模型额度自动轮换**、**飞书自建机器人 / Google Chat / Slack / 企微毫秒级主动推送**以及 **`Auto-Next on PASS` 多跳自动续派**。

![FleetNexus 架构示意图](docs/assets/fleetnexus-architecture.svg)

---

## 为什么选择 FleetNexus？

| 核心维度 | 单机 IDE 智能体 | 传统 GitHub Actions | **FleetNexus（星枢）** |
| :--- | :--- | :--- | :--- |
| **算力覆盖范围** | 仅限当前打开的笔记本 | 云端标准虚拟机，难调本地显卡/引擎 | **Linux CUDA + Win11 UE5/Blender + macOS Xcode + 云端节点统一编排** |
| **CI 运行时费用** | $0 | 按分钟计费 / 私有库额度受限 | **$0 GitHub Actions 成本**（本地拉取 + 免费边缘 Worker） |
| **物理双系统防撞车** | 无感知 | 离线报错或重复抢单 | **双系统物理互斥锁**（自动检测同伴心跳并挂起 `Waiting Host Boot`） |
| **多模型额度耗尽处理** | 遇到 `429` 停机等待人工切换 | 直接报错中断流水线 | **三级自动降级与跨引擎切换**（`Antigravity` → `Helium` → `Codex` → `Hermes`） |
| **主动提醒与自动续派** | 被动等待用户在对话框发消息 | 静态 YAML 难以动态决策 | **飞书机器人秒级主动推送 + `Auto-Next on PASS` 自动续派下一台机器（限 5 跳）** |
| **客户端授权弹窗干扰** | 批量更新 Notion 时频繁弹出 `Allow` | 无 | **零 `Allow` 弹窗打扰**（边缘 REST 直写 `Notified = true`） |
| **故障自愈与阻塞诊断（v1.2）** | 遇到配置/依赖报错直接中断停住 | 需人工翻查散落日志并手动重跑 | **全链不断流切换 + 自动自愈重试（`Auto-Repair Pass` / 隔离失效 MCP）+ 阻塞脱敏日志自动入库回传** |

---

## 全自动派单、三级配额轮换与链式推进流程

![FleetNexus 执行与配额轮换流程图](docs/assets/fleetnexus-pipeline-flow.svg)

---

## 四大智能体引擎与模型分级路由规则

FleetNexus 原生支持 **4 类异构 Agent 引擎**，并内置经过生产验证的模型档位与配额自愈策略（可在 `config/fleet_topology.yaml` 与 `.env` 中自由定制）：

| 智能体引擎 | 核心分工场景 | 默认调用模式 / 模型档位 | 额度耗尽自愈 / 独立盲审分工 |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** (`agy`) | 全栈架构、跨模块重构、多文件主力开发 | 默认 **`orchestrator` 模式**（`gemini-pro-orchestrator`：**Carbon** 规划 + **Claude Opus 5.5** 或 **Helium** 执行） | 只读检测本地 `agy-powertools` 配额采样；遇 `429` 或池耗尽自动切 `gemini-helium-high`，再耗尽自动切 `codex` |
| **OpenAI Codex** (`codex exec`) | 3D 建模管线、Shader 与复杂算法主控开发 | 复杂开发/建模主控：**`gpt-6.3-astra`**（非 Git 目录自动注入 `--skip-git-repo-check`） | 当 Antigravity 为主开发时，Codex 固定选用 **`gpt-6.2-sol`** 执行只读独立盲审（`review:codex`） |
| **Hermes Agent** (`hermes`) | 多领域 Profile 巡检、研究摘要与脚本开发 | 开发模式默认 **`--model auto --source cli`**（支持 `-p finance/legal` 隔离） | 在主力编码引擎处于冷却期时自动承接兜底任务，并自动重命名归档会话 |
| **WorkBuddy** (`workbuddy`) | 财务发票核验、合同比对、桌面轻量 RPA | 固定采用 **`hy4.1-flash`**（受控 `workbuddy-inbox/` 任务包投递协议） | 严格限制在轻量节点运行，绝不触碰核心代码仓库分支 |

---

## 5 分钟快速安装与启动流程

### 第一步：克隆仓库并运行双语安装向导
```bash
git clone https://github.com/NeXT-Scene/FleetNexus.git
cd FleetNexus
pip install -e .

# 运行中文环境体检，自动初始化 .env (权限 0600) 与 config/fleet_topology.yaml
python3 scripts/setup_wizard.py --lang zh --init-files
```

### 第二步：一键创建 Notion 跨端派单数据库
在 Notion 中新建一个空白页面并授权给你的 Notion Internal Integration，随后执行：
```bash
export NOTION_API_KEY="ntn_你的集成密钥"
python3 scripts/provision_notion_hub.py --parent-page-id <32位父页面ID> --write-env
```
脚本会自动创建包含完整状态流转、目标机器、引擎标签、`Notified` 通知位及 `Auto-Next on PASS` 流水线字段的调度总表，并将 `NOTION_DISPATCH_DB_ID` 安全写入 `.env`。

### 第三步：部署 Cloudflare 边缘事件同步中枢（兼容免费层）
```bash
cd cloudflare-worker
npx wrangler secret put CF_SYNC_TOKEN
npx wrangler secret put NOTION_API_KEY
npx wrangler secret put NOTION_DISPATCH_DB_ID
# 可选：接入飞书自建应用机器人主动推送（复用已有飞书 Agent 即可）
npx wrangler secret put FEISHU_APP_ID
npx wrangler secret put FEISHU_APP_SECRET
npx wrangler secret put FEISHU_RECEIVE_ID
npx wrangler deploy
```

### 第四步：在各台电脑安装后台守护服务与免密 SSH 组网
- **Linux（`systemd --user`）或 macOS（`LaunchAgent`）**：
  ```bash
  bash scripts/install_node_unix.sh --host host:linux-gpu
  # macOS 主力工作站示例：
  bash scripts/install_node_unix.sh --host host:mac-studio
  ```
- **Windows 11（`Scheduled Task` 计划任务）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/install_node_windows.ps1 -HostId "host:win-3d"
  ```
- **跨平台免密 SSH 组网辅助脚本（自动处理 Windows 管理员 `administrators_authorized_keys` 权限坑）**：
  ```bash
  bash scripts/setup_ssh_mesh.sh
  ```

### 第五步：开启 Gemini Business / Enterprise 连接器工具级自动免审批（告别 `Allow` 弹窗）
在 **Gemini Business / Team / Enterprise** 中，只配置 `Workspace data permissions` 仅对 Google 原生套件生效；若 GitHub 或 Notion 连接器工具停留在未配置（默认 `Ask`）或 `Allow if safe`（`AUTO_GUARDIAN`），调用 `issue_write` 建 Issue 或调用 `notion-create-pages` 写派单队列时**仍会每次弹出手动 `Allow` 确认卡**。使用内置的 `gemini-allow` 工具即可一键应用经过生产验证的三级权限矩阵（**GitHub 86/98 项 + Notion 50/79 项设为 `Allow` 免审批**，同时将删文件/删库/删页等高危动作锁在 **`Ask`**）：

```bash
# 方式 A：输出 2 分钟 Admin 后台（gemini.admin.google.com）速查清单（利用批量打底省去 80% 点击）
fleet-nexus gemini-allow checklist --lang zh

# 方式 B：生成（或加 --dispatch 直接下发）一次性浏览器 Agent 自动代配指令（适配 Hermes + ego-browser / Playwright）
fleet-nexus gemini-allow agent-prompt --lang zh --allow-orgs "your-org"
```
👉 完整原理解析与双语操作手册：[**`docs/GEMINI_BUSINESS_AUTO_ALLOW.md`**](docs/GEMINI_BUSINESS_AUTO_ALLOW.md)

---

## 接入 MCP 客户端或安装为 Agent Skill

### 方式一：标准 MCP Server 接入（适用于 Gemini CLI / Antigravity / Claude / Cursor / Hermes）
将 `setup_wizard.py` 输出的配置粘贴至客户端 `settings.json` 或 `.cursor/mcp.json`：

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

### 方式二：安装为 Agent Skill（适用于 Gemini Enterprise / Agent Registry / Claude Code）
直接将 `skills/fleet-nexus/` 目录加载为技能（中文环境可将 `SKILL.zh-CN.md` 设为 `SKILL.md`），即可在对话中自动触发硬件匹配、四引擎配额路由与无弹窗回执查询。

---

## 测试验证与安全边界

```bash
# 运行完整单元测试（覆盖硬件路由、双系统互斥锁、额度降级、MCP JSON-RPC 协议与零机密扫描）
python3 -m unittest discover -s tests -v
```

- **Worktree 分支隔离**：所有代码仓任务均在独立 `.agy-worktrees/` 中执行并仅提交 **Draft PR**，严禁直接修改 `main` 分支。
- **可控自主推进**：`Auto-Next on PASS` 强制执行最大 5 跳上限（`Max Hops = 5`）与高危指令拦截（`rm -rf`、`drop table`、`force push` 等自动转人工审批）。
- **零隐私/零密钥泄露保证**：仓库内置自动化正则扫描测试，确保不含任何 API 密钥、私有页面 UUID 或内网真实 IP。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源，由 **[NeXT SCENE](https://github.com/NeXT-Scene)** 维护与贡献。
