# FleetNexus 四引擎模型路由与配额级联规范 (`references/model_routing.md`)

## 1. 四大智能体引擎定位与默认模型档位

| 引擎标识 | 适用场景 | 默认模式 / 模型参数 | 辅助或跨审角色 |
| :--- | :--- | :--- | :--- |
| `antigravity` (`agy`) | 全栈架构、多文件重构、跨模块协调开发 | `orchestrator` 模式 (`--model gemini-pro-orchestrator`：`carbon` 规划 + `claude-opus-5-5-high` / `gemini-helium-high` 执行) | 可作为独立复核器 (`review:antigravity`) |
| `codex` (`codex exec`) | 3D 建模管线、复杂算法/系统级主控开发 | 主控开发：`-m gpt-6.3-astra --json`（非仓库目录自动加 `--skip-git-repo-check`） | 当 Antigravity 主开发时，Codex 固定用 `-m gpt-6.2-sol` 做只读盲审 (`review:codex`) |
| `hermes` (`hermes chat`) | 自动化巡检、多 Profile 领域研究、轻量脚本开发 | 开发模式：`--model auto --quiet --source cli`（配合 `-p <profile>` 隔离上下文） | 在 Antigravity 与 Codex 均限流时承接兜底任务 |
| `workbuddy` | 票据核验、法务文档比对、桌面轻量 RPA | 收发件箱协议（固定标记 `hy4.1-flash`） | 仅做结构化归档，不直接修改核心代码分支 |

## 2. 三级自动配额检查与故障转移机制 (Quota Cascade)

1. **前置只读探针（Pre-flight Check）**：
   - 读取本机 `~/.gemini/antigravity/plugin_data/agy-powertools/quota-samples.json`（只读，不修改用户账号配置）。
   - 若检测到 `claude` 池剩余比例 `<= 1%`，自动跳过 Opus 直接以 `gemini-helium-high` 启动；若 `claude` 与 `gemini` 双池耗尽，立即触发跨引擎切换。
2. **运行时限流捕获（Intra-Engine Fallback）**：
   - 捕获返回码与标准错误中的 `429 Too Many Requests`、`RESOURCE_EXHAUSTED`、`quota exceeded`、`配额已用完` 等信号，自动从 `gemini-pro-orchestrator` 无缝切换至 `gemini-helium-high` 重试。
3. **跨引擎兜底与冷却保护（Cross-Engine Failover）**：
   - 若 Antigravity 全池限流，自动沿节点 `fallback_chain` 切换至 `codex` (`gpt-6.3-astra`) -> `hermes` (`auto`)。
   - 若全部候选引擎均触发限流，任务置为 `Quota Cooldown`，写入 `[RECEIPT_META] outcome: COOLDOWN` 并通过飞书机器人告警，绝不死循环空转。

## 3. 自主链式推进 (`Auto-Next on PASS`) 安全边界

- 仅当上一跳回执满足 `outcome: PASS` 且任务开启 `Auto-Advance = Auto-Next on PASS` 时，Cloudflare Edge Worker 自动解析 `Next Task Spec` 创建下一跳任务。
- **硬上限**：单条 `Pipeline ID` 最多自动推进 `5` 跳（`Max Hops = 5`）。
- **高危词门禁**：若下一跳指令包含 `rm -rf`、`drop table`、`force push`、`payment`、`publish release` 等高危操作词，自动暂停并转为人工审批并在飞书告警。
