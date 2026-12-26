# FleetNexus Architecture Deep Dive · 核心架构深潜 (EN / 中文)

![FleetNexus Architecture](assets/fleetnexus-architecture.svg)

---

## 1. Dual-Ledger Split-Brain Prevention / 双账本防脑裂一致性设计

**English**:  
Relying solely on GitHub Actions costs CI minutes and struggles with heterogeneous GPU/GUI workstations behind NAT; relying solely on Notion lacks native Git branch/PR lifecycle coupling. FleetNexus combines **Notion Dispatch Queue DB** (human-friendly control plane & pipeline dashboard) with **GitHub Issues** (repo-native issue/PR audit trail), bridged by a stateless **Cloudflare Worker**:
- **Canonical Deduplication Key**: Every task resolves to a deterministic `dedup_key` (`GitHub Issue URL` when linked, otherwise `notion://<page_id>`). Each node maintains `.dedup_<host>.json` scoped by `(dedup_key, YYYY-MM-DD, host_id)` to guarantee at-most-once daily execution per host even if a webhook retries.
- **Zero-Popup Edge State Commits**: Watchdog sweeps and `Notified = true` updates happen directly inside the Cloudflare Worker over Notion REST API—eliminating per-row interactive `Allow` confirmation dialogs in desktop AI clients.

**中文说明**：  
单纯依赖 GitHub Actions 会消耗高昂分钟数且难以调度内网异构显卡/3D 工作站；单纯依赖 Notion 又缺少代码分支与 PR 闭环。FleetNexus 采用 **Notion 派单队列 + GitHub Issues 双保险账本**：
- **幂等防重键（`dedup_key`）**：优先以 `GitHub Issue URL` 为唯一幂等键（无仓库任务则用 `notion://<page_id>`），节点本地维护按天隔离的 `.dedup_<host>.json` 单写者状态，彻底杜绝 Webhook 重放导致的重复执行。
- **边缘直写消除 `Allow` 弹窗**：巡检补推与 `Notified = true` 标记全部由 Cloudflare Worker 直接通过 Notion REST API 完成，不在对话客户端批量调用写工具，实现 **0 弹窗静默闭环**。

---

## 2. Physical Dual-Boot Mutex & KV Coalescing / 物理双系统互斥锁与 KV 写合并

**English**:  
Many robotics and 3D studios dual-boot a single high-end GPU tower between **Ubuntu (ROS2/CUDA)** and **Windows 11 (UE5/CAD)**. If tasks queue for the dormant OS, naive schedulers mark the node dead or corrupt shared mounts.
- FleetNexus groups sibling OS partitions under `mutex_groups` in `config/fleet_topology.yaml`.
- Active nodes send heartbeats coalesced to `900s` (15m) for mutex members and `3600s` (60m) for standalone nodes—keeping KV writes under **15% of Cloudflare's 1,000/day free tier**.
- If sibling OS `A` was seen within `1800s` (30m), sibling `B` tasks transition cleanly to `Waiting Host Boot` (`hold_mutex`) or reroute to `backup_host`.

**中文说明**：  
针对同一台高配工作站安装 **Ubuntu + Windows 双系统**的典型场景，`FleetPolicyEngine` 通过 30 分钟滑动心跳窗口执行物理互斥保护；同时客户端与边缘 Worker 双重限频（互斥节点 15 分钟落盘一次、普通节点 60 分钟一次），轻松跑在 Cloudflare 免费额度之内。

---

## 3. Four-Engine Quota Cascade / 四引擎三级配额自愈机制

![Pipeline & Quota Cascade](assets/fleetnexus-pipeline-flow.svg)

1. **Pre-Flight Local Telemetry (`agy-powertools`)**: Reads `quota-samples.json` strictly read-only before spawning `agy`. If Claude pool `<= 1%`, jumps straight to `gemini-helium-high`.
2. **Intra-Engine Fallback**: On HTTP `429` / `RESOURCE_EXHAUSTED`, retries transparently from `gemini-pro-orchestrator` (`carbon` + `claude-opus-5-5-high`) to `gemini-helium-high`.
3. **Cross-Engine Failover & Blind Review**:
   - Primary failover chain: `antigravity` → `codex` (`gpt-6.3-astra`) → `hermes` (`auto`).
   - Heterogeneous blind review: When `antigravity` writes the feature branch, `codex` audits `git diff origin/HEAD...HEAD` read-only using **`gpt-6.2-sol`** before marking the Draft PR `Review Ready`.

---

## 4. Structured `[RECEIPT_META]` & Bounded `Auto-Next on PASS` / 自主多跳流水线

Every terminal receipt begins with a machine-parsable header:
```text
[RECEIPT_META]
task_id: <notion_page_id>
host: host:linux-gpu
engine: antigravity
outcome: PASS
next_hint: ADVANCE
pipeline: pipe-ros2-release (hop 1)
```
When `outcome == PASS` and `Auto-Advance == Auto-Next on PASS`, the Cloudflare Edge Worker parses `Next Task Spec` and mints `Hop N+1` automatically—subject to **two hard safety gates**:
1. **Max Hops Cap (`<= 5`)**: Prevents runaway recursive agent loops.
2. **High-Risk Keyword Human Gate**: Automatically halts and alerts on Feishu/Chat if the next prompt contains destructive or external-commitment terms (`rm -rf`, `drop table`, `force push`, `payment`, `publish release`).
