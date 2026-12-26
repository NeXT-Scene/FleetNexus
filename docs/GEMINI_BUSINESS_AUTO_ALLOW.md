# Gemini Business / Team / Enterprise Zero-Popup Auto-Allow Guide · 连接器免审批直通配置指南

[**Part 1: English Guide**](#part-1--english-guide) · [**第二部分：简体中文完整配置指南**](#第二部分--简体中文完整配置指南)

---

## Part 1 — English Guide

When using **Gemini Business**, **Gemini Team (Standard / Premium)**, or **Gemini Enterprise** as the central conversational orchestrator for **FleetNexus**, you want routine actions—creating GitHub branches/PRs/Issues and dispatching tasks to your Notion queue—to execute **without** pausing on `Agent needs your permission -> Allow` confirmation cards every single turn.

### 1. Why Confirmation Popups Still Appear (3 Common Traps)

| Trap | What Happens | Why It Doesn't Stop GitHub / Notion Popups |
| :--- | :--- | :--- |
| **Trap 1: End-User `Customize -> Connectors`** | Users open `enterprise.gemini.google.com` -> `Customize -> Connectors` | Only displays `✓ Authorized` + `Disconnect`—per-tool governance lives exclusively in **Gemini Admin Console** (`gemini.admin.google.com`). |
| **Trap 2: Only Configuring `Workspace data permissions`** | Admin sets `Always allow` under `Configurations -> Google Workspace -> Workspace data permissions` | Governs **Google Workspace apps only** (Gmail, Drive, Docs, Sheets, Calendar, Chat). Has zero effect on third-party MCP connectors like GitHub or Notion. |
| **Trap 3: Leaving Tools on `Allow if safe` (`AUTO_GUARDIAN`)** | Admin bulk-sets all connector tools to `Allow if safe` (or leaves only `create_branch` / `push_files` on `Allow`) | Under `Allow if safe`, Gemini runs read-only queries silently, **but dynamically flags state-mutating writes** (such as GitHub `issue_write` or Notion `notion-create-pages` / `notion-update-page`) for manual confirmation! |

> **Why not set all 177 tools to `Allow`?**
> Blindly clicking `Set all tools -> Allow` exposes irreversible destructive actions (`delete_file`, `create_repository_ruleset`, `notion-delete-pages`, `notion-delete-databases`) without human review. FleetNexus ships a **production-verified 3-tier matrix** (`Allow` / `Ask` / `Allow if safe`) in [`config/gemini_connector_policies.yaml`](../config/gemini_connector_policies.yaml).

---

### 2. Recommended 3-Tier Connector Matrix (`Next Scene` Production Baseline)

| Connector | Admin Console Path | `Allow` (`ALLOWED` — Zero Popup) | `Ask` (Mandatory Human Gate) | `Allow if safe` (`AUTO_GUARDIAN` + New Tools Default) |
| :--- | :--- | :--- | :--- | :--- |
| **GitHub** *(98 tools)* | `Library -> Connectors -> GitHub -> Manage access` *(Scope: Organization)* | **86 tools**: All 70 read/list/search/get tools + **16 routine dev & dispatch writes**: `Create Branch`, `Push Files`, `Create Or Update File`, `Create Pull Request`, `Update Pull Request`, `Update Pull Request Branch`, `Pull Request Review Write`, `Add Comment To Pending Review`, `Add Reply To Pull Request Comment`, `Issue Write`, `Sub Issue Write`, `Add Issue Comment`, `Update Issue Comment`, `Label Write`, `Projects Write`, `Discussion Comment Write` | **4 tools**: `Delete File`, `Create Repository`, `Create Repository Ruleset`, `Actions Run Trigger` | **8 remaining writes** (incl. `Merge Pull Request`, `Fork Repository`, Gists, Custom Properties) + `Access for new tools = Allow if safe` *(pass `--allow-merge-pr` to promote `Merge Pull Request` to `Allow`)* |
| **Notion** *(79 tools)* | `Library -> Connectors -> Notion -> Manage access` *(Scope: Organization)* | **50 tools**: All 44 read/fetch/search/query/list/view tools + **6 Dual-Ledger & doc writes**: `Create Pages`, `Update Page`, `Create Comment`, `Update Comment`, `Create Database`, `Update Data Source` | **3 tools**: `Delete Pages`, `Delete Databases`, `Move Pages` | **26 remaining writes** + `Access for new tools = Allow if safe` |
| **Google Workspace** | `Configurations -> Google Workspace -> Workspace data permissions` | `Internal sharing`, `Access to internal data`, `Access to external data` -> **`Always allow`** | `External sharing` -> **`Always require user approval`** *(with `Except for trusted contacts` + `Allow automatic approvals`)* | — |

---

### 3. Two Ways to Apply in 2 Minutes

#### Option A: Manual Fast-Setup via CLI Checklist (80% Fewer Clicks)

Generate the formatted checklist locally:

```bash
fleet-nexus gemini-allow checklist --lang en
# Inspect a single tool's recommended tier and rationale:
fleet-nexus gemini-allow check-tool --connector github --tool issue_write
```

1. Sign in to `https://gemini.admin.google.com` as an administrator -> **Library** -> **Connectors**.
2. Click **Manage access** on **GitHub** (and then **Notion**).
3. Click **Set all tools** -> **`Allow if safe`** first (sets the baseline in 1 click), and set **Access for new tools** -> **`Allow if safe`** at the bottom.
4. Flip the listed read + routine orchestration write tools to **`Allow`**, and lock the 4 GitHub / 3 Notion destructive tools to **`Ask`**.
5. Click **Save**, wait for `Connector settings saved.`, and reopen `Manage access` once to confirm `Allow` persisted. *(Propagation takes 1–3 minutes; test in a **new** conversation.)*

#### Option B: Automated One-Shot Setup via Local Browser Agent (Zero Manual Clicking)

If you run a local browser-capable agent (**Hermes Agent + `ego(lite)` browser**, **Playwright MCP**, or **Claude Computer Use**) on a workstation where your admin browser profile is already signed in, FleetNexus generates a strictly bounded, **one-shot setup prompt** (no credential logging, stops cleanly on 2FA, verifies persistence by reopening dialogs, saves local screenshots, and closes the temporary browser Space immediately):

```bash
# Print the ready-to-run prompt (customize /u/0/ or /u/1/ and owned GitHub orgs):
fleet-nexus gemini-allow agent-prompt \
  --lang en \
  --admin-url "https://gemini.admin.google.com/u/0/" \
  --web-url "https://enterprise.gemini.google.com/u/0/" \
  --allow-orgs "your-github-org,your-github-username"

# Or dispatch it directly to a workstation in your FleetNexus Notion queue:
fleet-nexus gemini-allow agent-prompt \
  --lang en \
  --allow-orgs "your-github-org" \
  --dispatch --host host:mac-studio --engine hermes
```

---

## 第二部分 — 简体中文完整配置指南

在使用 **Gemini Business**、**Gemini Team（标准版 / 高级版）** 或 **Gemini Enterprise** 作为 **FleetNexus（星枢）** 总控大脑时，最影响体验的痛点就是每次建分支、提 Issue 或向 Notion 派单总表写任务时反复弹出 `Agent needs your permission -> Allow` 确认卡片。

### 1. 为什么配了权限还是弹 `Allow`？（三大常见误区）

1. **误区一：只在用户端 `Customize -> Connectors` 里找开关**
   个人网页端的连接器卡片只显示 `✓ Authorized` 和 `Disconnect`，没有任何工具级免审开关；逐工具权限位于管理员后台 **`gemini.admin.google.com` → `Library` → `Connectors` → `Manage access`**。
2. **误区二：只配了 `Workspace data permissions`**
   `Configurations -> Google Workspace -> Workspace data permissions` **只管 Google 原生套件**（Gmail、Drive、Docs、Calendar、Chat），不管 GitHub、Notion 等外部 MCP 连接器。
3. **误区三：把建 Issue / 写 Notion 留在了 `Allow if safe`（`AUTO_GUARDIAN`）**
   比如只把 `Create Branch` / `Push Files` 设成了 `Allow`，其余 90 多个工具选了 `Allow if safe`。在 `Allow if safe` 档位下，只读查询会自动放行，但**凡是改变外部系统状态的写入提案**（例如 GitHub 的 `issue_write` 建/改 Issue，或 Notion 的 `notion-create-pages` / `notion-update-page` 写派单表），仍会被 `AUTO_GUARDIAN` 拦截并弹出手动 `Allow` 卡片！

---

### 2. 生产验证的三级权限矩阵（免弹窗 + 防删库兼顾）

切忌偷懒把全部工具一刀切设为 `Allow`（会导致删文件、删 Notion 数据库无拦截）。FleetNexus 已将经过真实多机集群验证的矩阵内置于 [`config/gemini_connector_policies.yaml`](../config/gemini_connector_policies.yaml)：

- **GitHub 连接器（共 98 项工具，Organization 级）**
  - **设为 `Allow`（86 项，免审批直通）**：全部 70 项只读检索工具 + **16 项高频研发与双账本派单写工具**：
    - 代码与 PR：`Create Branch`、`Push Files`、`Create Or Update File`、`Create Pull Request`、`Update Pull Request`、`Update Pull Request Branch`、`Pull Request Review Write`、`Add Comment To Pending Review`、`Add Reply To Pull Request Comment`
    - Issue 与项目管理：`Issue Write`、`Sub Issue Write`、`Add Issue Comment`、`Update Issue Comment`、`Label Write`、`Projects Write`、`Discussion Comment Write`
  - **设为 `Ask`（4 项，高危强制人工确认）**：`Delete File`、`Create Repository`、`Create Repository Ruleset`、`Actions Run Trigger`
  - **保持 `Allow if safe`（8 项其余写操作 + `Access for new tools` 默认值）**：含 `Merge Pull Request` 等（若希望自动合并 PR 也免点，可在命令行加 `--allow-merge-pr`）。
- **Notion 连接器（共 79 项工具，Organization 级）**
  - **设为 `Allow`（50 项，免审批直通）**：全部 44 项检索/抓取/数据源查询/视图读取工具 + **6 项派单与文档协作写工具**：`Create Pages`、`Update Page`、`Create Comment`、`Update Comment`、`Create Database`、`Update Data Source`
  - **设为 `Ask`（3 项，防误删兜底）**：`Delete Pages`、`Delete Databases`、`Move Pages`
  - **保持 `Allow if safe`（26 项其余写操作 + `Access for new tools` 默认值）**。
- **Google Workspace 数据权限（`Configurations -> Google Workspace -> Workspace data permissions`）**
  - `Internal sharing`、`Access to internal data`、`Access to external data` 设为 **`Always allow`**；`External sharing` 保持 **`Always require user approval`**（勾选 `Except for trusted contacts` 与 `Allow automatic approvals`）。

---

### 3. 两种一键落地方式

#### 方式一：终端输出中文速查表，2 分钟手动点完（省去 80% 重复点击）

```bash
# 输出完整中文分步清单
fleet-nexus gemini-allow checklist --lang zh

# 查询任意单个工具的推荐档位与原因
fleet-nexus gemini-allow check-tool --connector github --tool issue_write
```

> **操作省时技巧**：进入 `Manage access` 后，先点顶部的 **`Set all tools` -> `Allow if safe`** 一键打底，再把上述写工具与只读工具切为 `Allow`、把 4 项 GitHub / 3 项 Notion 破坏性工具切为 `Ask`，点击 **Save** 后重开一次弹窗确认显示为 `Allow` 即可（约 1～3 分钟同步生效，**新建对话**即享零弹窗）。

#### 方式二：交由本地浏览器 Agent 一次性自动代配（Hermes + `ego(lite)` / Playwright）

如果你的某台主力机（如 Mac 或 Linux）装有可操作浏览器的本地 Agent（如 **Hermes + `ego(lite)` 浏览器**、**Playwright MCP** 等）并已登录管理员账号，可直接生成带安全护栏的**一次性后台配置指令**（独立后台 Space 运行不抢鼠标焦点、严禁读取打印任何 Cookie/Token、遇 2FA 自动停机、保存后重开校验并截图留档、配完立即关闭临时 Space，不驻留任何轮询点击外挂）：

```bash
# 方式 2A：生成中文指令直接交给本机 Hermes 执行（按实际浏览器账号槽位调整 /u/0/ 或 /u/1/）
PROMPT="$(fleet-nexus gemini-allow agent-prompt \
  --lang zh \
  --admin-url 'https://gemini.admin.google.com/u/0/' \
  --web-url 'https://enterprise.gemini.google.com/u/0/' \
  --allow-orgs 'your-org,your-username')"

hermes chat -q "$PROMPT" --source cli --model auto

# 方式 2B：直接写入 FleetNexus Notion 队列派发给指定机器自动完成
fleet-nexus gemini-allow agent-prompt \
  --lang zh \
  --allow-orgs "your-org" \
  --dispatch --host host:mac-studio --engine hermes
```
