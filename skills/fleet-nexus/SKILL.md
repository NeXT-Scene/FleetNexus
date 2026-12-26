---
name: fleet-nexus
description: >-
  Orchestrate multi-machine, multi-agent coding and ops tasks across Linux, macOS, Windows, and Cloud nodes via FleetNexus (Notion + GitHub dual ledger + Cloudflare Edge Event Bus). Automatically applies hardware-aware routing, dual-boot mutex guards, 4-engine model quota cascades (Antigravity Carbon/Opus/Helium, Codex GPT-6.3-Astra / GPT-6.2-Sol, Hermes auto, WorkBuddy Hy4.1-flash), and real-time Feishu/Chat notifications. Use when: dispatching tasks across remote machines, selecting optimal compute nodes or agent models, checking remote execution receipts, or chaining multi-step agent pipelines (including from pasted specs or logs). Don't use for: single-machine Q&A, generic text rewriting, or ordinary email/calendar tasks unrelated to remote multi-agent orchestration.
created_by: skill_creator
---

# FleetNexus Multi-Machine & Multi-Agent Orchestration Skill

Coordinate heterogeneous local workstations and 24x7 cloud nodes running Google Antigravity, OpenAI Codex, Hermes Agent, and WorkBuddy without consuming GitHub Actions minutes or triggering confirmation popups.

## Workflow & Tool Selection Logic

Run `scripts/fleet_cli.py` relative to the directory containing this `SKILL.md` (and consult `references/model_routing.md` for detailed quota-cascade rules):

1. **Compute Hardware & Model Route First**
   - Even when the user pastes raw logs, specs, or feature requests directly into chat, compute the hardware & engine route before dispatching:
     ```bash
     python3 scripts/fleet_cli.py route --query 'task summary or workload keywords'
     ```
   - Hardware routing map:
     - `ros2` / `cuda` / `isaac` / `embodied` -> `host:linux-gpu`
     - `unreal` / `blender` / `3d` / `shader` / `miniprogram` -> `host:win-3d`
     - `unity` / `xcode` / `ios` / `fullstack` -> `host:mac-studio`
     - `invoice` / `contract` / `rpa` / `daily-brief` -> `host:mac-lite` (lightweight node; heavy builds strictly forbidden)
     - Pure backend / schema / unit tests -> `host:cloud-worker`

2. **Four-Engine Model Selection & Quota Cascade Rules**
   - **Antigravity (`engine:antigravity`)**: Defaults to `orchestrator` mode (`gemini-pro-orchestrator`: `carbon` planner + `claude-opus-5-5-high` / `gemini-helium-high` executor). Reads local `agy-powertools` quota metrics read-only; cascades automatically to `gemini-helium-high` and then `codex` on HTTP 429 / quota exhaustion.
   - **Codex (`engine:codex`)**: Uses `gpt-6.3-astra` when acting as primary engine for 3D modeling or complex systems engineering; uses `gpt-6.2-sol` when acting as blind cross-reviewer (`review:codex`) behind Antigravity. Appends `--skip-git-repo-check` automatically on non-repo ops tasks.
   - **Hermes (`engine:hermes`)**: Uses `--model auto` with isolated profile flags (`-p <profile>`).
   - **WorkBuddy (`engine:workbuddy`)**: Uses `hy4.1-flash` inbox/outbox packet staging.

3. **Dispatch & Autonomous Pipeline Chaining**
   - Dispatch via `scripts/fleet_cli.py` (or the `fleet-nexus` MCP Server tools `fleet_dispatch_task` / `fleet_get_task_status` if mounted):
     ```bash
     python3 scripts/fleet_cli.py dispatch \
       --title 'Short task title' \
       --host 'host:linux-gpu' \
       --engine 'antigravity' \
       --review 'review:codex' \
       --auto-advance 'Notify Only' \
       --prompt 'Self-contained instructions and verification commands'
     ```
   - Set `--auto-advance 'Auto-Next on PASS'` with `--next-task-spec` for multi-hop pipelines (enforced cap: `Max Hops = 5` + high-risk keyword human gate).

4. **Check Receipts Without Confirmation Popups**
   - Read live status and `[RECEIPT_META]` outcomes via:
     ```bash
     python3 scripts/fleet_cli.py status --task-id 'NOTION_PAGE_ID'
     ```

5. **Configure Gemini Business / Enterprise Per-Tool Auto-Allow (`gemini-allow`)**
   - When Gemini Business, Gemini Team, or Gemini Enterprise prompts `Agent needs your permission -> Allow` on GitHub `issue_write` or Notion `notion-create-pages` / `notion-update-page` (because `Workspace data permissions` only cover Google apps and `Allow if safe` still gates mutative writes), consult `references/gemini_connector_governance.md` and run:
     ```bash
     python3 scripts/fleet_cli.py gemini-allow --mode checklist --lang en
     python3 scripts/fleet_cli.py gemini-allow --mode agent-prompt --lang en --admin-url 'https://gemini.admin.google.com/u/0/'
     ```

## Domain Guardrails

- **Dual-Boot Mutex**: Never force tasks onto a dormant dual-boot partition while its sibling OS has an active heartbeat (< 30 minutes).
- **Lightweight Node Isolation**: Never schedule heavy compilation, ROS2, Unity, or Unreal workloads on `host:mac-lite`, and do not list excluded heavy steps as side notes.
- **Zero Hardcoded Secrets**: Read `NOTION_API_KEY` and `NOTION_DISPATCH_DB_ID` strictly from environment variables or `~/.config/fleet-nexus/.env`.
