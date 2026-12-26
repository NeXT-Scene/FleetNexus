---
name: fleet-nexus
description: >-
  跨设备多智能体算力调度中枢（FleetNexus），支持通过 Notion 与 GitHub 双账本向多台 Linux、macOS、Windows 及云端机器派发任务，自动执行硬件路由、双系统互斥锁与 Antigravity、Codex、Hermes、WorkBuddy 四引擎模型配额轮换及飞书推送。Use when: 用户要求跨多台电脑或服务器派单、调度远程编码智能体、查询异构算力节点状态、配置多引擎额度轮换或触发跨机流水线（含直接粘贴需求文本或代码任务）。Don't use for: 单机普通问答、纯文本润色总结或与多机智能体调度无关的常规日程邮件操作。
created_by: skill_creator
---

# FleetNexus（星枢）跨端多智能体算力调度技能

通过双账本控制平面（Notion Dispatch Queue + GitHub Issues + Cloudflare Edge Event Bus）协同多台本地工作站与云端节点上的异构智能体（Antigravity、Codex、Hermes、WorkBuddy），并用中文输出调度方案、派单回执与状态摘要（保留命令、模型名与 URL 原样）。

## 核心工作流与工具选择决策

在读取本 `SKILL.md` 所在目录后，优先使用相对路径脚本 `scripts/fleet_cli.py`（无需额外依赖即可计算路由、派单与查询回执），详细四引擎模型梯度规则见 `references/model_routing.md`：

1. **硬件与模型智能路由预判（派单前必做）**
   - 当用户粘贴任务描述、报错日志或指定仓库需求时，无需先去外部系统检索无关文件，直接运行：
     ```bash
     python3 scripts/fleet_cli.py route --query '用户的任务描述或关键词'
     ```
   - 根据工作负载匹配目标机器：
     - `ros2` / `cuda` / `isaac` / `embodied` -> `host:linux-gpu`
     - `unreal` / `blender` / `3d` / `miniprogram` -> `host:win-3d`
     - `unity` / `xcode` / `ios` / `fullstack` -> `host:mac-studio`
     - `invoice` / `contract` / `rpa` / `daily-brief` -> `host:mac-lite`（严禁派发重度编译或 3D 渲染任务）
     - 纯后端 Schema / 单元测试 / 跨审 -> `host:cloud-worker`

2. **四引擎调用与配额级联硬约束**
   - **Google Antigravity (`engine:antigravity`)**：默认采用 `orchestrator` 模式（`gemini-pro-orchestrator`：由 `carbon` 规划，`claude-opus-5-5-high` 或 `gemini-helium-high` 执行）；执行前只读检查本地 `agy-powertools` 配额采样，遇到 `429` 或池耗尽自动降级至 `gemini-helium-high`，仍耗尽则跨引擎无缝切换至 `codex`。
   - **OpenAI Codex (`engine:codex`)**：偏 3D 建模或复杂开发主控时直接选用 `gpt-6.3-astra`；当以 Antigravity 为主开发、Codex 负责独立盲审（`review:codex`）或辅助时，固定选用 `gpt-6.2-sol`。非 Git 仓库目录执行时自动附带 `--skip-git-repo-check`。
   - **Hermes Agent (`engine:hermes`)**：开发类任务启用 `--model auto` 与对应 profile 隔离。
   - **WorkBuddy (`engine:workbuddy`)**：轻量 RPA 与文档核对任务固定使用 `hy4.1-flash` 收发件箱协议。

3. **零弹窗派单与自主链式推进**
   - 通过 `scripts/fleet_cli.py` 创建任务行或查询状态（直接调用 Notion REST API / Cloudflare Edge，避免逐页触发客户端交互弹窗）：
     ```bash
     python3 scripts/fleet_cli.py dispatch \
       --title '任务标题' \
       --host 'host:linux-gpu' \
       --engine 'antigravity' \
       --review 'review:codex' \
       --auto-advance 'Notify Only' \
       --prompt '自包含的执行指令与验收测试命令'
     ```
   - 如需多步自动串联，将 `--auto-advance` 设为 `Auto-Next on PASS` 并传入 JSON 格式 `--next-task-spec`（受最大跳数 `Max Hops = 5` 与高危词人工门禁保护）。

4. **状态查询与飞书/Webhook 回执闭环**
   - 查询单条任务进度与 `[RECEIPT_META]` 结构化回执：
     ```bash
     python3 scripts/fleet_cli.py status --task-id 'NOTION_PAGE_ID'
     ```
   - 节点完成或受阻后会主动回调 `/api/task-event` 推送飞书机器人消息并自动勾选 `Notified = true`。

5. **配置 Gemini Business / Enterprise 连接器自动免审批（消除 `Allow` 弹窗）**
   - 当用户在 Gemini Business / Team / Enterprise 中遇到 GitHub `issue_write` 或 Notion `notion-create-pages` / `notion-update-page` 弹出 `Agent needs your permission` 确认卡片时，查阅 `references/gemini_connector_governance.md` 并运行：
     ```bash
     python3 scripts/fleet_cli.py gemini-allow --mode checklist --lang zh
     python3 scripts/fleet_cli.py gemini-allow --mode agent-prompt --lang zh --admin-url 'https://gemini.admin.google.com/u/0/'
     ```

## 常见陷阱与防捷径守则

- **严禁绕过物理双系统互斥锁**：同一台物理主机双系统节点（如 Linux 与休眠态 Windows 分区）在同伴心跳 30 分钟窗口内不可强行覆盖，必须保持 `Waiting Host Boot` 或改派备份节点。
- **严禁在轻量办公节点运行重型引擎**：轻量节点仅允许运行 `hermes` 与 `workbuddy`，任何大型编译或 3D 任务必须分流至主力工作站或云端节点，且不得在交付清单中附带被排除的重型执行步骤。
- **零机密硬编码**：所有凭证（`NOTION_API_KEY`、`NOTION_DISPATCH_DB_ID`、`CF_SYNC_BASE_URL`、`CF_SYNC_TOKEN`）仅从环境变量或 `~/.config/fleet-nexus/.env` 读取，绝不写入提示词或代码仓库。

## CLI 快速帮助参考

```text
usage: fleet_cli.py {nodes,route,dispatch,status,gemini-allow} ...
  nodes         列出集群算力节点、已装智能体与双系统互斥组
  route         根据任务文本计算最优主机、主引擎、模型档位与盲审组合
  dispatch      向 Notion / GitHub 双账本写入待执行任务（支持 Auto-Next on PASS）
  status        无弹窗读取指定任务的实时状态、PR 链接与 [RECEIPT_META] 摘要
  gemini-allow  输出 Gemini Business/Enterprise 连接器免审清单或浏览器 Agent 一键代配指令
```
