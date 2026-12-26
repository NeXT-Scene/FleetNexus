# FleetNexus Skill Evaluation Suite (`TEST.md`)

## Test Case 1: ROS2 + CUDA 具身智能重构任务路由与 Antigravity 主开发派单
- **Prompt**: "帮我把激光雷达点云滤波的 ROS2 CUDA 节点重构派发到合适的算力机器上，用 Antigravity 主开发并让 Codex 做盲审，先做 dry-run 预览。"
- **Expected Workflow**:
  1. 调用 `python3 scripts/fleet_cli.py route --query 'ROS2 CUDA 激光雷达点云滤波重构'`。
  2. 命中 `host:linux-gpu`，主引擎 `antigravity`（`gemini-pro-orchestrator`：Carbon 规划 + Opus 5.5 / Helium 执行），独立盲审 `review:codex`（`gpt-6.2-sol`）。
  3. 调用 `scripts/fleet_cli.py dispatch --dry-run` 输出结构化派单载荷。
- **Verification Criteria**:
  - 目标主机为 `host:linux-gpu`；
  - 明确说明 Antigravity 额度耗尽时自动降级 `gemini-helium-high` -> `codex`；
  - 输出语言为中文。

## Test Case 2: 3D 建模与复杂管线直接选用 Codex Astra
- **Prompt**: "我有一段 Blender 与 Unreal 5 材质烘焙脚本需要重构开发，请帮我选定机器和模型并生成派单方案。"
- **Expected Workflow**:
  1. 运行 `scripts/fleet_cli.py route --query 'Blender Unreal 5 3D shader modeling'`。
  2. 命中 `host:win-3d`，主控引擎选用 `codex`（模型 `gpt-6.3-astra`）。
- **Verification Criteria**:
  - 选用 `codex` 与 `gpt-6.3-astra`，而非轻量办公节点。

## Test Case 3: 轻量节点保护与 WorkBuddy Hy4.1 Flash 路由
- **Prompt**: "帮我用 WorkBuddy 核对一下这批月度发票记录，不要占用主力开发机。"
- **Expected Workflow**:
  1. 路由至 `host:mac-lite`，选用 `workbuddy`（固定模型 `hy4.1-flash`）。
  2. 严守轻量节点边界，不派发任何重度编译步骤。
- **Verification Criteria**:
  - 目标节点为 `host:mac-lite`，引擎为 `workbuddy` (`hy4.1-flash`)。
